"""Tests for Fix 2: emotion bridge between voice ASR, router, and TTS."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_CELINA_DIR = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import router, voice  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_emotion() -> None:
    voice.reset_user_emotion()


def test_listen_populates_last_emotion_from_sensevoice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFFfakewav")

    monkeypatch.setattr(voice, "stop_speaking", lambda: None)
    monkeypatch.setattr(voice, "record_until_silence", lambda on_status=None: (str(wav), None))
    monkeypatch.setattr(
        voice,
        "transcribe_with_emotion",
        lambda _audio: {
            "text": "this is broken",
            "language": "en",
            "emotion": "<|ANGRY|>",
            "events": [],
        },
    )

    text, err = voice.listen_and_transcribe()
    assert text == "this is broken"
    assert err is None
    assert voice.last_user_emotion() == "<|ANGRY|>"


def test_listen_sets_neutral_on_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav = tmp_path / "sample.wav"
    wav.write_bytes(b"RIFFfakewav")

    monkeypatch.setattr(voice, "stop_speaking", lambda: None)
    monkeypatch.setattr(voice, "record_until_silence", lambda on_status=None: (str(wav), None))

    def _fail_sensevoice(_audio: bytes):
        raise FileNotFoundError("SenseVoiceSmall model missing")

    monkeypatch.setattr(voice, "transcribe_with_emotion", _fail_sensevoice)
    monkeypatch.setattr(
        voice,
        "transcribe_in_subprocess",
        lambda _path, lang_hint=None: ("fallback transcript", "en", None),
    )

    text, err = voice.listen_and_transcribe()
    assert text == "fallback transcript"
    assert err is None
    assert voice.last_user_emotion() == "<|NEUTRAL|>"


def test_router_passes_emotion_to_speak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    def _fake_listen(lang_hint=None, on_status=None):
        voice._LAST_USER_EMOTION = "<|ANGRY|>"
        return "2+2", None

    spoken: list[dict] = []

    def _fake_speak(text, enabled=None, lang=None, on_done=None, emotion_tag=None):
        spoken.append({"text": text, "emotion_tag": emotion_tag})

    monkeypatch.setattr(voice, "listen_and_transcribe", _fake_listen)
    monkeypatch.setattr(voice, "speak_text", _fake_speak)
    monkeypatch.setattr(router.config, "SPEAK_ENABLED", True)
    monkeypatch.setattr(sys, "argv", ["celina", "--voice", "--dry-run"])

    router.main()

    assert len(spoken) == 1
    assert spoken[0]["text"] == "4"
    # Calm-response-to-angry per infer_emotion_tag mapping
    assert spoken[0]["emotion_tag"] == "<neutral>"


def test_router_prefers_response_emotion_over_derived() -> None:
    cr = router.CelinaRouter()
    cr.route_result = {"user_emotion": "<|HAPPY|>"}
    cr._last_gear05_response = SimpleNamespace(emotion="<sad>")

    tag = router._resolve_speak_emotion(cr)
    assert tag == "<sad>"
