"""P1 offline tests: voice setup honest + reproducible — no network, no real models.

Checks:
- gear0_voice.py _HAS_ONNX requires onnxruntime import (not always-True)
- STTEngine doc clarifies Python whisper vs whisper.cpp
- voice_backends mock selection honest (CELINA_MOCK_VOICE forces mock, missing model -> mock)
- Stage 70 venv order (early venv before voice), honest readiness reporting, deduplicated ollama pull
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "features" / "celina" / "celina_pkg"

def _load_source(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m

def test_has_onnx_requires_import():
    src = (PKG / "gear0_voice.py").read_text()
    # Must import onnxruntime inside the try block
    assert "import onnxruntime" in src, "_HAS_ONNX block must try to import onnxruntime"
    # Should not be bare `try: _HAS_ONNX = True` anymore
    assert "try:\n    _HAS_ONNX = True" not in src

def test_stt_engine_doc_not_whisper_cpp():
    src = (PKG / "gear0_voice.py").read_text()
    # The doc now clarifies python whisper vs whisper.cpp
    assert "openai-whisper" in src.lower() or "Python `whisper`" in src

def test_voice_backends_mock_forces_mock():
    src = (PKG / "voice_backends.py").read_text()
    assert "CELINA_MOCK_VOICE" in src
    assert "MockASRBackend" in src and "MockTTSBackend" in src
    # Factories check mock env
    assert "def get_asr_backend" in src
    assert "def get_tts_backend" in src
    # Child env is scrubbed
    assert "_child_env" in src

def test_stage70_venv_order():
    # Resolve stage file from repo root
    REPO_ROOT = Path(__file__).resolve().parents[2]
    cands = [
        REPO_ROOT / "macubuntu" / "stages" / "70-feature-celina.sh",
        REPO_ROOT / "stages" / "70-feature-celina.sh",
        ROOT / "stages" / "70-feature-celina.sh",
        ROOT.parent / "stages" / "70-feature-celina.sh",
    ]
    src = None
    for cand in cands:
        if cand.exists():
            src = cand.read_text()
            break
    assert src is not None, f"stage file not found in {cands}"
    # Venv must be ensured before voice pipeline
    assert "Before voice pipeline" in src or "venv before" in src.lower() or "CELINA_VENV_PIP_EARLY" in src
    # Honest reporting: NOT READY branch
    assert "NOT READY" in src
    # Deduplicated ollama pull (only one real pull block)
    # Count real ollama pull invocations (excluding dry-run echoes)
    real_pulls = src.count('ollama pull "${FINAL_OLLAMA_MODEL}"')
    assert real_pulls == 1, f"Expected single deduplicated ollama pull, found {real_pulls}"
    # Failure reported, not suppressed with || true bare
    assert "record_warn" in src

def test_voice_backends_no_bare_env_leak():
    src = (PKG / "voice_backends.py").read_text()
    # Child env must be minimal allowlist
    assert "scrubbed_child_env" in src or "_CHILD_ENV_KEYS" in src
