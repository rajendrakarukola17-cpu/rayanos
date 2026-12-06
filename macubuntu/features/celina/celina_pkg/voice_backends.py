"""Sensory backends for Celina's voice pipeline (Gear 0.5, Agent 3).

Two interfaces — :class:`ASRBackend` (hearing) and :class:`TTSBackend`
(speaking) — with one real implementation and one deterministic mock each.
Call sites talk only to the interfaces, so whether today's audio comes from
SenseVoice/Svara or from a fixture and a sine wave is a *deployment* fact,
not a code fact.

Selection rule (this is the whole point of the module)
-----------------------------------------------------
``get_asr_backend()`` / ``get_tts_backend()`` choose by the presence of the
model file on disk, not by a build flag:

  * ``CELINA_MOCK_VOICE=1``  -> force the mock (tests, CI, this sandbox)
  * otherwise, if a real backend can construct itself -> use it
  * otherwise -> mock, with an INFO line saying why

The real path requires both a model in ``models/`` and its executable.

Why a mock is not a stub
------------------------
The mock emits real, analysable audio: a 1-second sine WAV whose frequency
encodes the emotion tag. That makes the contract testable end to end —
``infer_emotion_tag()`` -> ``speak()`` -> FFT peak — which is exactly the
chain a real backend would occupy. A mock that returned ``b""`` would let a
broken call path pass.

"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import struct
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Repo root is four levels up from celina_pkg/voice_backends.py:
#   <repo>/macubuntu/features/celina/celina_pkg/voice_backends.py
_REPO_ROOT = Path(__file__).resolve().parents[4]
MODELS_DIR = _REPO_ROOT / "models"
FIXTURES_DIR = _REPO_ROOT / "macubuntu" / "tests" / "fixtures"
OPS_BIN_DIR = _REPO_ROOT / "macubuntu" / "ops" / "bin"

SENSEVOICE_GGUF = "sensevoice-small-q8_0.gguf"
SVARA_GGUF = "svara-tts-v1.gguf"

# 16 kHz mono 16-bit PCM — the contract both backends return and the tests assert.
SAMPLE_RATE = 16_000
SAMPLE_WIDTH = 2
CHANNELS = 1
MOCK_SECONDS = 1.0

# Emotion encodings. The capitalised form is what SenseVoice emits (a special
# token), the angle-bracket form is what Svara accepts. Keeping both here, in
# one place, is what lets ``infer_emotion_tag`` guarantee it hands TTS a tag the
# real backend would also understand.
EMOTION_NEUTRAL = "<neutral>"
EMOTION_HAPPY = "<happy>"
EMOTION_SAD = "<sad>"
EMOTION_ANGER = "<anger>"

# Mock pitch per tag. Chosen far enough apart that a 4096-point FFT on a 1 s
# 16 kHz frame separates them by >100 Hz, i.e. no test can pass by accident.
# Spacing matters: adjacent tags must be far enough apart that a noisy or short
# frame cannot land closer to a neighbour's peak than its own. G3/E4/A4/D5 leaves
# >100 Hz between every pair (134/110/147), which the tests verify rather than
# assume. An earlier C4/G4/A4/C5 table left only 48 Hz between anger and
# neutral and passed the per-tag tests while failing the separation one — which
# is exactly why the separation assertion exists.
MOCK_FREQ: dict[str, float] = {
    EMOTION_SAD: 196.0,  # G3
    EMOTION_ANGER: 330.0,  # E4
    EMOTION_NEUTRAL: 440.0,  # A4
    EMOTION_HAPPY: 587.0,  # D5
}


# --- child-process environment ------------------------------------------------
#
# Both binaries below are third-party executables given paths to our audio and
# model files. Handing them os.environ by inheritance leaks every secret the
# daemon happens to hold (AWS_*, OPENAI_API_KEY, ANTHROPIC_API_KEY,
# GITHUB_TOKEN) and every loader-injection variable (LD_PRELOAD,
# LD_LIBRARY_PATH, PYTHONPATH), which turns "run a TTS binary" into arbitrary
# code execution under our credentials. This is the same defect #34 fixed for
# the Landlock runner, so we call the same helper rather than re-deriving the
# allowlist and drifting from it.
_CHILD_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LANGUAGE",
    "TERM",
    "TMPDIR",
    "XDG_RUNTIME_DIR",
)


def _child_env() -> dict[str, str]:
    """Minimal allowlisted environment for a voice-model child process.

    Delegates to :func:`landlock_policy.scrubbed_child_env` when importable so
    there is exactly one definition of "safe child env" in the codebase;
    falls back to this module's copy of the same allowlist if that import
    fails, because a voice backend must not become unusable over a missing
    optional dependency. Both paths keep only PATH/HOME/locale/TMPDIR and the
    ``LC_*`` family.
    """
    try:
        from .landlock_policy import scrubbed_child_env

        return scrubbed_child_env()
    except Exception:  # pragma: no cover - exercised only if the import breaks
        env = {k: os.environ[k] for k in _CHILD_ENV_KEYS if k in os.environ}
        env.update({k: v for k, v in os.environ.items() if k.startswith("LC_")})
        return env


def _guard_flag_value(value: str) -> str:
    """Neutralise a leading dash before it is passed as a flag's argument.

    ``svara-tts`` takes free text via ``-t``. Text beginning with ``-`` would be
    parsed as another option by most argv parsers, so a caller could smuggle
    flags into the binary (``-t "--output-file /etc/...``). We cannot use the
    usual ``--`` terminator because it is only honoured *before* positional
    arguments and ``-t`` here takes an option value, and we cannot switch to
    stdin because svara-tts has no documented stdin mode.

    So: prefix one space. A leading space is semantically inert for speech
    synthesis (leading whitespace is not spoken) but makes the value a
    non-flag token, which any POSIX argv parser treats as data. This is the
    documented contract: **svara-tts -t always receives a value that does not
    begin with '-'**.
    """
    if value.startswith("-"):
        return " " + value
    return value


class ModelNotAvailable(RuntimeError):
    """Raised when a real backend's model file or runtime is absent.

    Never caught by callers as a crash: the factory selects a mock instead.
    It exists so "the model is not here" is distinguishable from "the model
    is here and failed", which are very different deployment problems.
    """


@dataclass(frozen=True)
class TranscriptionResult:
    """What a hearing backend returns.

    ``emotion`` is a SenseVoice-style token (``<|HAPPY|>``); ``events`` holds
    audio-event tags (laughter, applause, ...), empty when none were detected.
    """

    text: str
    language: str
    emotion: str
    events: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "emotion": self.emotion,
            "events": list(self.events),
        }


# ---------------------------------------------------------------------------
# Interfaces
# ---------------------------------------------------------------------------


class ASRBackend(ABC):
    """Hearing. ``transcribe`` must return text/language/emotion/events."""

    name: str = "abstract"

    @abstractmethod
    def transcribe(self, audio_bytes: bytes) -> dict[str, Any]:
        """Transcribe ``audio_bytes`` and report emotion plus audio events."""

    def is_real(self) -> bool:
        """True for backends backed by an actual model file."""
        return False


class TTSBackend(ABC):
    """Speaking. ``speak`` must return 16 kHz mono 16-bit PCM WAV bytes."""

    name: str = "abstract"

    @abstractmethod
    def speak(self, text: str, emotion_tag: str | None = None) -> bytes:
        """Render ``text`` to WAV bytes, applying ``emotion_tag`` as prosody."""

    def is_real(self) -> bool:
        return False


# ---------------------------------------------------------------------------
# Mock backends — deterministic, and honestly analysable
# ---------------------------------------------------------------------------


def _load_fixture(name: str) -> dict[str, Any]:
    path = FIXTURES_DIR / f"asr_{name}.json"
    try:
        loaded: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or malformed -> neutral
        return {
            "text": "",
            "language": "en",
            "emotion": "<|NEUTRAL|>",
            "events": [],
        }
    if not isinstance(loaded, dict):
        return {"text": "", "language": "en", "emotion": "<|NEUTRAL|>", "events": []}
    data: dict[str, Any] = loaded
    data.setdefault("events", [])
    return data


class MockASRBackend(ASRBackend):
    """Reads an ``asr_*.json`` fixture instead of running SenseVoice.

    The fixture is selected by a hash of the first 64 bytes of audio, which
    makes the choice stable for a given input and lets tests pick a fixture by
    varying the audio prefix — without pretending to do speech recognition.
    """

    name = "mock-sensevoice"

    def transcribe(self, audio_bytes: bytes) -> dict[str, Any]:
        digest = hashlib.sha256(audio_bytes[:64]).digest()
        names = ["happy", "angry", "neutral", "telugu"]
        chosen = names[digest[0] % len(names)]
        data = _load_fixture(chosen)
        # Neutral is the contractually safe fallback: if the chosen fixture is
        # unusable we must still return a well-formed dict.
        if not data.get("text") and chosen != "neutral":
            data = _load_fixture("neutral")
        data["fixture"] = chosen
        return data


class MockTTSBackend(TTSBackend):
    """Emits a real sine-wave WAV whose pitch encodes the emotion tag.

    ``last_call`` records ``(text, emotion_tag)`` so a test can prove the tag
    reached ``speak()`` through the same call site the real backend occupies.
    """

    name = "mock-svara"

    def __init__(self) -> None:
        self.last_call: tuple[str, str | None] | None = None

    def speak(self, text: str, emotion_tag: str | None = None) -> bytes:
        tag = emotion_tag or EMOTION_NEUTRAL
        self.last_call = (text, tag)
        freq = MOCK_FREQ.get(tag, MOCK_FREQ[EMOTION_NEUTRAL])
        return render_sine_wav(freq, seconds=MOCK_SECONDS, noisy=(tag == EMOTION_ANGER))

    def is_real(self) -> bool:
        return False


def render_sine_wav(
    freq_hz: float,
    *,
    seconds: float = MOCK_SECONDS,
    sample_rate: int = SAMPLE_RATE,
    noisy: bool = False,
    amplitude: float = 0.35,
) -> bytes:
    """Render a 16 kHz mono 16-bit WAV of a sine at ``freq_hz``.

    Deterministic: the noise added for ``<anger>`` is a fixed low-amplitude
    sawtooth-ish term, not ``random()``, so two renders of the same tag are
    byte-identical and a test may compare them.
    """
    n = int(sample_rate * seconds)
    frames = bytearray()
    for i in range(n):
        t = i / sample_rate
        sample = amplitude * math.sin(2.0 * math.pi * freq_hz * t)
        if noisy:
            # Periodic, deterministic "roughness" — enough to sharpen the
            # spectrum without burying the fundamental the test looks for.
            sample += 0.05 * (((i * 37) % 100) / 100.0 - 0.5)
        clipped = max(-1.0, min(1.0, sample))
        frames += struct.pack("<h", int(clipped * 32767))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def dominant_frequency(wav_bytes: bytes) -> float:
    """Return the dominant frequency of a WAV, in Hz.

    Used by tests to verify the mock's pitch contract and the emotion tag's
    audibility. Prefers numpy; falls back to a Goertzel-style scan so the test
    still works in a minimal venv.
    """
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    samples = [s[0] / 32768.0 for s in struct.iter_unpack("<h", raw)]
    if not samples:
        return 0.0

    try:
        import numpy as np  # local import: numpy is optional for the package
    except ImportError:
        np = None  # type: ignore[assignment]

    if np is not None:
        arr = np.asarray(samples, dtype="float64")
        window = np.hanning(arr.size)
        spectrum = np.abs(np.fft.rfft(arr * window))
        freqs = np.fft.rfftfreq(arr.size, d=1.0 / rate)
        return float(freqs[int(np.argmax(spectrum))])

    # Pure-Python fallback: coarse scan in 1 Hz steps then one refinement pass.
    best_f, best_mag = 0.0, -1.0
    for f in range(80, 1200):
        w = 2.0 * math.pi * f / rate
        re = sum(s * math.cos(w * i) for i, s in enumerate(samples))
        im = sum(s * math.sin(w * i) for i, s in enumerate(samples))
        mag = re * re + im * im
        if mag > best_mag:
            best_f, best_mag = float(f), mag
    return best_f


# ---------------------------------------------------------------------------
# Real backends — written, inactive until the model files land
# ---------------------------------------------------------------------------


class RealSenseVoiceBackend(ASRBackend):
    """SenseVoiceSmall ASR + emotion via the FunASR GGUF executable."""

    name = "sensevoice"

    def __init__(
        self,
        *,
        model_path: Path | None = None,
        binary: Path | None = None,
    ) -> None:
        self.binary = binary or OPS_BIN_DIR / "llama-funasr-sensevoice"
        self.model_path = model_path or MODELS_DIR / SENSEVOICE_GGUF
        _require_voice_files("SenseVoice", self.binary, self.model_path)

    def is_real(self) -> bool:
        return True

    def transcribe(self, audio_bytes: bytes) -> dict[str, Any]:
        return self._transcribe_binary(audio_bytes)

    def _transcribe_binary(self, audio_bytes: bytes) -> dict[str, Any]:
        import subprocess
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
            tmp.write(audio_bytes)
            tmp.flush()
            try:
                proc = subprocess.run(
                    # "--json", not "---json": the triple-hyphen form is not a flag
                    # FunASR recognises, so the binary would have emitted its default
                    # (non-JSON) output and json.loads() below would have failed on
                    # every real transcription.
                    [str(self.binary), "-m", str(self.model_path), "-f", tmp.name, "--json"],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=_child_env(),
                )
            except subprocess.TimeoutExpired as exc:
                # subprocess.run terminates and reaps the child before raising;
                # convert that lifecycle failure into the backend's honest
                # unavailable signal instead of leaking a raw timeout.
                raise ModelNotAvailable("SenseVoice transcription timed out") from exc
            except OSError as exc:
                raise ModelNotAvailable(f"SenseVoice executable failed to start: {exc}") from exc
        if proc.returncode != 0:
            raise ModelNotAvailable(
                f"SenseVoice binary failed (rc={proc.returncode}): {proc.stderr.strip()[:400]}"
            )
        try:
            payload = json.loads(proc.stdout)
        except (TypeError, ValueError) as exc:
            raise ModelNotAvailable("SenseVoice returned invalid JSON") from exc
        return {
            "text": str(payload.get("text", "")),
            "language": str(payload.get("language", "unknown")),
            "emotion": str(payload.get("emotion", "<|NEUTRAL|>")),
            "events": list(payload.get("events", [])),
        }


class RealSvaraBackend(TTSBackend):
    """Svara-TTS v1 via the ``ops/bin/svara-tts`` GGUF executable.

    The emotion tag is appended to the text (``"...<happy>"``) because that is
    how Svara is driven, and it is the only channel through which a model's
    affect becomes audible prosody.
    """

    name = "svara"

    def __init__(
        self,
        *,
        model_path: Path | None = None,
        binary: Path | None = None,
    ) -> None:
        self.binary = binary or OPS_BIN_DIR / "svara-tts"
        self.model_path = model_path or MODELS_DIR / SVARA_GGUF
        _require_voice_files("Svara-TTS", self.binary, self.model_path)

    def is_real(self) -> bool:
        return True

    def speak(self, text: str, emotion_tag: str | None = None) -> bytes:
        tag = emotion_tag or EMOTION_NEUTRAL
        tagged = f"{text}{tag}"
        return self._speak_binary(tagged)

    def _speak_binary(self, tagged_text: str) -> bytes:
        import subprocess
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "out.wav"
            try:
                proc = subprocess.run(
                    [
                        str(self.binary),
                        "-m",
                        str(self.model_path),
                        "-t",
                        _guard_flag_value(tagged_text),
                        "-o",
                        str(out),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    env=_child_env(),
                )
            except subprocess.TimeoutExpired as exc:
                raise ModelNotAvailable("Svara-TTS synthesis timed out") from exc
            except OSError as exc:
                raise ModelNotAvailable(f"Svara-TTS executable failed to start: {exc}") from exc
            if proc.returncode != 0 or not out.exists():
                raise ModelNotAvailable(
                    f"Svara-TTS failed (rc={proc.returncode}): {proc.stderr.strip()[:400]}"
                )
            return out.read_bytes()


# ---------------------------------------------------------------------------
# Factory — the selection rule, in one place
# ---------------------------------------------------------------------------


@dataclass
class BackendSelection:
    asr: ASRBackend
    tts: TTSBackend
    asr_reason: str
    tts_reason: str

    def summary(self) -> dict[str, str]:
        return {
            "asr": self.asr.name,
            "tts": self.tts.name,
            "asr_reason": self.asr_reason,
            "tts_reason": self.tts_reason,
        }


def _require_voice_files(name: str, binary: Path, model: Path) -> None:
    """Reject missing runtime inputs before advertising a backend as real."""
    if not model.is_file() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise ModelNotAvailable(
            f"{name} unavailable: requires model at {model} and executable at {binary}"
        )


def _mock_forced() -> bool:
    return os.environ.get("CELINA_MOCK_VOICE") == "1"


def select_backends() -> BackendSelection:
    """Decide both backends once, without logging or telemetry.

    Split out from :func:`log_backend_selection` so tests can inspect the
    decision without touching the telemetry database.
    """
    if _mock_forced():
        return BackendSelection(
            MockASRBackend(), MockTTSBackend(), "CELINA_MOCK_VOICE=1", "CELINA_MOCK_VOICE=1"
        )

    try:
        asr: ASRBackend = RealSenseVoiceBackend()
        asr_reason = "model and binary present"
    except ModelNotAvailable as exc:
        asr = MockASRBackend()
        asr_reason = str(exc)

    try:
        tts: TTSBackend = RealSvaraBackend()
        tts_reason = "model and binary present"
    except ModelNotAvailable as exc:
        tts = MockTTSBackend()
        tts_reason = str(exc)

    return BackendSelection(asr, tts, asr_reason, tts_reason)


def get_asr_backend() -> ASRBackend:
    """Hearing backend. Real when the model is on disk, mock otherwise."""
    return select_backends().asr


def get_tts_backend() -> TTSBackend:
    """Speaking backend. Real when the model is on disk, mock otherwise."""
    return select_backends().tts


def log_backend_selection(selection: BackendSelection | None = None) -> BackendSelection:
    """Log the backend choice once, to the logger and to telemetry.

    Called at startup (and by tests) so a deployment can answer "is this
    machine speaking with the real voice or a sine wave?" without reading code.
    """
    sel = selection or select_backends()
    logger.info(
        "voice backends: asr=%s (%s), tts=%s (%s)",
        sel.asr.name,
        sel.asr_reason,
        sel.tts.name,
        sel.tts_reason,
    )
    try:
        from . import telemetry

        telemetry.log_event("backend_status", sel.summary())
    except Exception as exc:  # telemetry must never break voice
        logger.debug("voice backend telemetry failed: %s", exc)
    return sel


__all__ = [
    "ASRBackend",
    "BackendSelection",
    "EMOTION_ANGER",
    "EMOTION_HAPPY",
    "EMOTION_NEUTRAL",
    "EMOTION_SAD",
    "FIXTURES_DIR",
    "MOCK_FREQ",
    "MODELS_DIR",
    "MockASRBackend",
    "MockTTSBackend",
    "ModelNotAvailable",
    "RealSenseVoiceBackend",
    "RealSvaraBackend",
    "SAMPLE_RATE",
    "TTSBackend",
    "TranscriptionResult",
    "dominant_frequency",
    "get_asr_backend",
    "get_tts_backend",
    "log_backend_selection",
    "render_sine_wav",
    "select_backends",
]
