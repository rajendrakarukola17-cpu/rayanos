"""Agent 3 / Voice: backend selection is model-file-driven, not code-driven.

This is the property that makes the whole Path B plan work: on a host with the
model files, the real backends activate with no code change. These tests pin
that ordering, so a future refactor cannot silently make it env-var-driven.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import voice_backends as vb  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("CELINA_MOCK_VOICE", raising=False)
    yield


class TestMockForcing:
    def test_env_var_forces_mocks(self, monkeypatch):
        monkeypatch.setenv("CELINA_MOCK_VOICE", "1")
        sel = vb.select_backends()
        assert sel.asr.name == "mock-sensevoice"
        assert sel.tts.name == "mock-svara"

    def test_only_the_value_1_counts(self, monkeypatch):
        """`CELINA_MOCK_VOICE=0` must not be read as truthy."""
        monkeypatch.setenv("CELINA_MOCK_VOICE", "0")
        sel = vb.select_backends()
        assert sel.asr_reason != "CELINA_MOCK_VOICE=1"

    def test_empty_value_does_not_force(self, monkeypatch):
        monkeypatch.setenv("CELINA_MOCK_VOICE", "")
        assert vb.select_backends().asr_reason != "CELINA_MOCK_VOICE=1"


class TestModelFileDriven:
    def test_mock_when_models_absent(self):
        sel = vb.select_backends()
        assert sel.asr.name == "mock-sensevoice"
        assert sel.tts.name == "mock-svara"
        assert "unavailable" in sel.asr_reason

    def test_reason_names_the_missing_paths(self):
        """The reason must be actionable, not just 'unavailable'."""
        sel = vb.select_backends()
        assert "sensevoice" in sel.asr_reason.lower()
        assert vb.SENSEVOICE_GGUF in sel.asr_reason
        assert vb.SVARA_GGUF in sel.tts_reason

    def test_models_alone_are_not_enough_without_a_runtime(self, tmp_path, monkeypatch):
        """A model file with no way to run it is not a working backend."""
        monkeypatch.setattr(vb, "MODELS_DIR", tmp_path)
        monkeypatch.setattr(vb, "OPS_BIN_DIR", tmp_path)
        for name in (vb.SENSEVOICE_GGUF, vb.SVARA_GGUF):
            (tmp_path / name).write_bytes(b"x" * 64)
        selection = vb.select_backends()
        assert not selection.asr.is_real()
        assert not selection.tts.is_real()

    def test_executable_alone_is_not_enough(self, tmp_path):
        binary = tmp_path / "executable"
        binary.touch(mode=0o755)
        for backend in (vb.RealSenseVoiceBackend, vb.RealSvaraBackend):
            with pytest.raises(vb.ModelNotAvailable):
                backend(model_path=tmp_path / "missing.gguf", binary=binary)

    def test_executable_activates_the_real_backend(self, tmp_path):
        """The primary activation path: an executable binary + model file."""
        binary = tmp_path / "fake-sensevoice"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)
        backend = vb.RealSenseVoiceBackend(model_path=model, binary=binary)
        assert backend.is_real()
        assert backend.name == "sensevoice"

    def test_svara_executable_activates(self, tmp_path):
        binary = tmp_path / "fake-svara"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)
        backend = vb.RealSvaraBackend(model_path=model, binary=binary)
        assert backend.is_real()

    def test_non_executable_binary_is_ignored(self, tmp_path):
        binary = tmp_path / "not-executable"
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o644)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)
        with pytest.raises(vb.ModelNotAvailable):
            vb.RealSenseVoiceBackend(model_path=model, binary=binary)


class TestFactoryFunctions:
    def test_get_asr_backend_returns_the_interface(self):
        assert isinstance(vb.get_asr_backend(), vb.ASRBackend)

    def test_get_tts_backend_returns_the_interface(self):
        assert isinstance(vb.get_tts_backend(), vb.TTSBackend)

    def test_mocks_report_not_real(self):
        assert not vb.MockASRBackend().is_real()
        assert not vb.MockTTSBackend().is_real()

    def test_factories_agree_with_select_backends(self, monkeypatch):
        monkeypatch.setenv("CELINA_MOCK_VOICE", "1")
        sel = vb.select_backends()
        assert vb.get_asr_backend().name == sel.asr.name
        assert vb.get_tts_backend().name == sel.tts.name


class TestSelectionReporting:
    def test_summary_has_all_four_keys(self):
        summary = vb.select_backends().summary()
        assert set(summary) == {"asr", "tts", "asr_reason", "tts_reason"}

    def test_summary_is_telemetry_serialisable(self):
        import json

        json.dumps(vb.select_backends().summary())  # must not raise

    def test_documented_model_filenames_match_the_manifest(self):
        """One filename, one truth: README, downloader and factories agree."""
        from celina_pkg import download_models

        assert vb.SENSEVOICE_GGUF in download_models.MANIFEST
        assert vb.SVARA_GGUF in download_models.MANIFEST
        readme = (REPO_ROOT.parent / "models" / "README.md").read_text(encoding="utf-8")
        assert vb.SENSEVOICE_GGUF in readme
        assert vb.SVARA_GGUF in readme
