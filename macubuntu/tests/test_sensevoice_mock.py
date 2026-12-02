"""Agent 3 / Voice: MockASRBackend contract (the hearing side, in this sandbox).

The mock reads `tests/fixtures/asr_*.json`. These tests pin the fixture
format, the determinism of selection, and the no-crash fallback, because a
backend that raises on odd input would take the whole voice loop down.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import voice_backends as vb  # noqa: E402

FIXTURES = REPO_ROOT / "tests" / "fixtures"
REQUIRED_KEYS = {"text", "language", "emotion", "events"}


@pytest.mark.parametrize("name", ["happy", "angry", "neutral", "telugu"])
class TestFixturesOnDisk:
    def test_fixture_exists_and_is_valid_json(self, name):
        path = FIXTURES / f"asr_{name}.json"
        assert path.is_file(), f"missing fixture {path}"
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert REQUIRED_KEYS <= set(payload), (
            f"asr_{name}.json missing {REQUIRED_KEYS - set(payload)}"
        )

    def test_fixture_shapes(self, name):
        payload = json.loads((FIXTURES / f"asr_{name}.json").read_text(encoding="utf-8"))
        assert isinstance(payload["text"], str)
        assert isinstance(payload["language"], str)
        assert payload["emotion"].startswith("<|"), "emotion must be a SenseVoice token"
        assert isinstance(payload["events"], list)

    def test_mock_returns_a_well_formed_dict(self, name):
        backend = vb.MockASRBackend()
        result = backend.transcribe(b"\x00" * 64)
        assert REQUIRED_KEYS <= set(result)
        assert isinstance(result["events"], list)


class TestEmotionTokens:
    def test_happy_fixture_token(self):
        assert json.loads((FIXTURES / "asr_happy.json").read_text())["emotion"] == "<|HAPPY|>"

    def test_angry_fixture_token(self):
        assert json.loads((FIXTURES / "asr_angry.json").read_text())["emotion"] == "<|ANGRY|>"

    def test_neutral_fixture_token(self):
        assert json.loads((FIXTURES / "asr_neutral.json").read_text())["emotion"] == "<|NEUTRAL|>"

    def test_telugu_fixture_is_telugu(self):
        payload = json.loads((FIXTURES / "asr_telugu.json").read_text())
        assert payload["language"] == "te"
        # A Telugu fixture with no Telugu script would not exercise the
        # language path at all.
        assert any("\u0c00" <= ch <= "\u0c7f" for ch in payload["text"])


class TestSelectionDeterminism:
    def test_same_input_same_fixture(self):
        backend = vb.MockASRBackend()
        first = backend.transcribe(b"abc" * 40)
        second = backend.transcribe(b"abc" * 40)
        assert first == second

    def test_all_four_fixtures_are_reachable(self):
        """Different audio prefixes must be able to reach every fixture."""
        backend = vb.MockASRBackend()
        seen = {backend.transcribe(bytes([i]) * 80)["fixture"] for i in range(60)}
        assert seen == {"happy", "angry", "neutral", "telugu"}, seen

    def test_short_input_does_not_raise(self):
        assert vb.MockASRBackend().transcribe(b"")


class TestResilience:
    def test_missing_fixture_falls_back_to_neutral(self, tmp_path, monkeypatch):
        monkeypatch.setattr(vb, "FIXTURES_DIR", tmp_path)
        result = vb.MockASRBackend().transcribe(b"\x00" * 64)
        assert result["emotion"] == "<|NEUTRAL|>"
        assert result["events"] == []

    def test_corrupt_fixture_falls_back(self, tmp_path, monkeypatch):
        monkeypatch.setattr(vb, "FIXTURES_DIR", tmp_path)
        for name in ("happy", "angry", "neutral", "telugu"):
            (tmp_path / f"asr_{name}.json").write_text("{not json")
        result = vb.MockASRBackend().transcribe(b"\x00" * 64)
        assert result["text"] == ""
        assert result["language"] == "en"
