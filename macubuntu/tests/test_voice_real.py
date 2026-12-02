"""Agent 3 / Voice: the real-model path, gated on CELINA_VOICE_REAL=1.

This file is skipped in CI and in the build sandbox, by design. It must never
be made to pass by weakening it: if the models are absent, the honest outcome
is a skip with a message naming what is missing.

Why it cannot run here
----------------------
* ``huggingface.co`` and ``hf-mirror.com`` both probe ``000`` from the build
  sandbox, so the GGUFs cannot be fetched.
* ``onnxruntime`` is not installed.
* No ``.gguf`` may be committed (``.gitattributes`` routes them to LFS, and LFS
  is not installed either).

On a networked host::

    ./populate_models.sh                 # fetch + verify the six models
    export CELINA_VOICE_REAL=1
    pytest macubuntu/tests/test_voice_real.py -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import voice_backends as vb  # noqa: E402

MODELS_DIR = REPO_ROOT.parent / "models"

pytestmark = pytest.mark.skipif(
    os.environ.get("CELINA_VOICE_REAL") != "1",
    reason=(
        "real-model path not enabled: set CELINA_VOICE_REAL=1 on a host that has "
        "models/sensevoice-small-q8_0.gguf and models/svara-tts-v1.gguf "
        "(huggingface.co is unreachable from the build sandbox)"
    ),
)


@pytest.fixture(scope="module")
def sensevoice():
    path = MODELS_DIR / vb.SENSEVOICE_GGUF
    if not path.exists():
        pytest.skip(f"{path} absent — run ./populate_models.sh first")
    return vb.RealSenseVoiceBackend(model_path=path)


@pytest.fixture(scope="module")
def svara():
    path = MODELS_DIR / vb.SVARA_GGUF
    if not path.exists():
        pytest.skip(f"{path} absent — run ./populate_models.sh first")
    return vb.RealSvaraBackend(model_path=path)


def test_real_asr_reports_all_four_fields(sensevoice):
    # Silence must still yield a well-formed dict, not an exception.
    result = sensevoice.transcribe(vb.render_sine_wav(440.0, seconds=0.5))
    assert set(result) == {"text", "language", "emotion", "events"}


def test_real_asr_emotion_is_a_sensevoice_token(sensevoice):
    result = sensevoice.transcribe(vb.render_sine_wav(440.0, seconds=0.5))
    assert result["emotion"].startswith("<|") and result["emotion"].endswith("|>")


def test_real_tts_returns_16khz_mono(svara):
    import io
    import wave

    data = svara.speak("namaste", emotion_tag="<happy>")
    with wave.open(io.BytesIO(data), "rb") as wf:
        assert wf.getframerate() == vb.SAMPLE_RATE
        assert wf.getnchannels() == 1


def test_real_tts_accepts_every_policy_tag(svara):
    """Every tag `infer_emotion_tag` can emit must be accepted by the model."""
    from celina_pkg.voice import infer_emotion_tag

    for emotion in ("<|ANGRY|>", "<|SAD|>", "<|HAPPY|>", "<|NEUTRAL|>"):
        data = svara.speak("test", emotion_tag=infer_emotion_tag(emotion))
        assert data[:4] == b"RIFF"


def test_real_backends_are_selected_when_present():
    if not (MODELS_DIR / vb.SENSEVOICE_GGUF).exists():
        pytest.skip("SenseVoice model absent")
    os.environ.pop("CELINA_MOCK_VOICE", None)
    assert vb.get_asr_backend().is_real()
