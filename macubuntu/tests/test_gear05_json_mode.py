"""Agent 3 / Gear 0.5: JSON mode wiring at the llama-server boundary.

`test_gear05_tool.py` covers parsing and validation. This file covers the
other half: that `response_format` actually reaches the request payload, and
that the model manifest matches `models/README.md`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear05  # noqa: E402

MODELS_README = REPO_ROOT.parent / "models" / "README.md"


class TestLlamaPayload:
    def test_json_mode_sets_response_format(self, monkeypatch):
        sent = {}

        class FakeServer:
            def __init__(self, **_kw):
                pass

            def chat(self, messages, **kwargs):
                sent["messages"] = messages
                sent["kwargs"] = kwargs
                return {"choices": [{"message": {"content": '{"a": 1}'}}]}

        monkeypatch.setattr("celina_pkg.llama_server.LlamaServer", FakeServer)
        out = gear05._llama_generate(Path("/m/x.gguf"), "do it", {"json_mode": True})
        assert out == '{"a": 1}'
        assert sent["kwargs"]["response_format"] == {"type": "json_object"}

    def test_no_json_mode_leaves_decoding_free(self, monkeypatch):
        sent = {}

        class FakeServer:
            def __init__(self, **_kw):
                pass

            def chat(self, messages, **kwargs):
                sent["kwargs"] = kwargs
                return {"choices": [{"message": {"content": "ok"}}]}

        monkeypatch.setattr("celina_pkg.llama_server.LlamaServer", FakeServer)
        gear05._llama_generate(Path("/m/x.gguf"), "do it", {})
        assert "response_format" not in sent["kwargs"]

    def test_max_tokens_passed_through(self, monkeypatch):
        sent = {}

        class FakeServer:
            def __init__(self, **_kw):
                pass

            def chat(self, messages, **kwargs):
                sent["kwargs"] = kwargs
                return {"choices": [{"message": {"content": "ok"}}]}

        monkeypatch.setattr("celina_pkg.llama_server.LlamaServer", FakeServer)
        gear05._llama_generate(Path("/m/x.gguf"), "do it", {"max_tokens": 64})
        assert sent["kwargs"]["max_tokens"] == 64


class TestManifest:
    def test_four_workers_declared(self):
        assert len(gear05.WORKER_MODELS) == 4

    def test_reasoning_worker_never_auto_selected(self):
        """~1 GB must only load via retry_reasoning(), with keep_alive=0."""
        assert gear05.WORKER_MODELS["lfm2.5-1.2b-thinking-q4_k_m.gguf"]["shapes"] == set()
        assert gear05.WORKER_MODELS["lfm2.5-1.2b-thinking-q4_k_m.gguf"]["keep_alive"] == 0
        for spec in gear05.WORKER_MODELS.values():
            assert "reasoning" not in spec["shapes"]

    def test_every_owned_shape_has_a_worker(self):
        covered = set()
        for spec in gear05.WORKER_MODELS.values():
            covered |= spec["shapes"]
        assert covered == set(gear05.GEAR05_TASK_SHAPES)

    def test_filenames_documented_in_models_readme(self):
        readme = MODELS_README.read_text(encoding="utf-8")
        for filename in gear05.WORKER_MODELS:
            assert filename in readme, f"{filename} missing from models/README.md"

    def test_voice_models_documented_in_models_readme(self):
        readme = MODELS_README.read_text(encoding="utf-8")
        assert "sensevoice-small-q8_0.gguf" in readme
        assert "svara-tts-v1.gguf" in readme

    def test_manifest_entries_reach_the_downloader(self):
        from celina_pkg import download_models

        for filename in gear05.WORKER_MODELS:
            assert filename in download_models.MANIFEST, filename
        assert "sensevoice-small-q8_0.gguf" in download_models.MANIFEST
        assert "svara-tts-v1.gguf" in download_models.MANIFEST

    def test_unverified_entries_are_flagged(self):
        """HF was unreachable at build time: every guessed URL must say so."""
        from celina_pkg import download_models

        for filename in download_models.UNVERIFIED_FILENAMES:
            assert filename in download_models.MANIFEST


class TestBackendStatus:
    def test_status_reports_every_role(self):
        status = gear05.backend_status()
        for spec in gear05.WORKER_MODELS.values():
            assert spec["role"] in status
        assert set(status.values()) <= {"present", "absent"}

    def test_status_reflects_filesystem(self, tmp_path, monkeypatch):
        monkeypatch.setattr(gear05, "MODELS_DIR", tmp_path)
        (tmp_path / "qwen3.5-0.8b-q5_k_m.gguf").write_bytes(b"x" * 32)
        status = gear05.backend_status()
        assert status["general"] == "present"
        assert status["tools"] == "absent"
