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
        """A model file with no way to run it is not a working backend.

        `onnxruntime` presence is part of the fixture, not of the machine. This
        used to read "onnxruntime is genuinely absent in this environment",
        which was true of the author's box and false of any host with
        `features/celina/requirements.txt` installed -- where the same test
        failed, because a real backend is a *legitimate* result when the
        runtime exists. Whether the module is importable is decided below, so
        the assertion no longer depends on what happens to be installed.
        """
        monkeypatch.setattr(vb, "MODELS_DIR", tmp_path)
        monkeypatch.setattr(vb, "_have_module", lambda name: False)
        assert not vb._have_module("onnxruntime"), "the runtime must be stubbed absent"
        (tmp_path / vb.SENSEVOICE_GGUF).write_bytes(b"x" * 64)
        with pytest.raises(vb.ModelNotAvailable):
            vb.RealSenseVoiceBackend(model_path=tmp_path / vb.SENSEVOICE_GGUF)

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

    def test_non_executable_binary_is_ignored(self, tmp_path, monkeypatch):
        """A non-executable `binary=` must not be treated as the real backend.

        Same hazard as the test above: with `onnxruntime` installed the
        constructor can succeed through the ONNX path even though the binary it
        was handed is unusable, so without stubbing the runtime this asserts
        nothing on a host that has it.
        """
        monkeypatch.setattr(vb, "_have_module", lambda name: False)
        assert not vb._have_module("onnxruntime"), "the runtime must be stubbed absent"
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


class TestRuntimePresenceIsStubbed:
    """The two tests above must not depend on what is installed on the host.

    Before this, `test_models_alone_are_not_enough_without_a_runtime` and
    `test_non_executable_binary_is_ignored` asserted a refusal that only
    happens when `onnxruntime` is missing. With `features/celina/requirements.txt`
    installed they failed -- a green suite on a bare box and a red one on a
    developer machine, for the same commit.

    These tests pin the isolation rather than the behaviour: the runtime
    question is answered by the fixture, so both outcomes are reachable
    regardless of the environment.
    """

    def test_a_model_with_the_runtime_present_is_a_real_backend(self, tmp_path, monkeypatch):
        """The other half of the branch: runtime present -> real backend."""
        monkeypatch.setattr(vb, "MODELS_DIR", tmp_path)
        monkeypatch.setattr(vb, "_have_module", lambda name: name == "onnxruntime")
        model = tmp_path / "m.onnx"
        model.write_bytes(b"x" * 16)

        backend = vb.RealSenseVoiceBackend(model_path=model)
        assert backend.is_real(), (
            "with the runtime stubbed present the ONNX path must activate; if "
            "this fails the suite is reading the machine again, not the fixture"
        )

    def test_the_two_environment_dependent_tests_stub_the_runtime(self):
        """A source guard: these two tests must keep their monkeypatch."""
        text = Path(__file__).resolve().read_text(encoding="utf-8")
        for name in (
            "test_models_alone_are_not_enough_without_a_runtime",
            "test_non_executable_binary_is_ignored",
        ):
            start = text.index(f"def {name}(")
            end = text.index("\n    def ", start)
            body = text[start:end]
            assert "_have_module" in body, (
                f"{name} no longer stubs `_have_module`; it will pass or fail "
                "depending on whether onnxruntime is installed"
            )
