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


# ---------------------------------------------------------------------------
# Real backend: subprocess invocation contract (issue #106)
# ---------------------------------------------------------------------------
#
# These exercise `RealSenseVoiceBackend._transcribe_binary` without the model:
# the binary is a stub script and `subprocess.run` is captured, so the tests
# assert on the *argv and env we hand the child*, which is where both bugs
# lived. Nothing here needs SenseVoice to be installed.


class TestBinaryEnvScrubbing:
    """Ambient secrets and loader vars must not reach the child (#34 invariant)."""

    SECRETS = {
        "AWS_SECRET_ACCESS_KEY": "AKIA-LEAK",
        "AWS_ACCESS_KEY_ID": "AKIA-ID-LEAK",
        "OPENAI_API_KEY": "sk-leak",
        "ANTHROPIC_API_KEY": "sk-ant-leak",
        "GITHUB_TOKEN": "ghp_leak",
        "LD_PRELOAD": "/tmp/evil.so",
        "LD_LIBRARY_PATH": "/tmp/evil",
        "PYTHONPATH": "/tmp/evil",
    }

    def _run_and_capture(self, monkeypatch, tmp_path):
        """Invoke _transcribe_binary and return the kwargs passed to subprocess.run."""
        for key, value in self.SECRETS.items():
            monkeypatch.setenv(key, value)

        binary = tmp_path / "sensevoice"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)

        captured: dict[str, object] = {}

        import subprocess as real_subprocess

        class _Proc:
            returncode = 0
            stdout = '{"text": "hi", "language": "en", "emotion": "<|NEUTRAL|>", "events": []}'
            stderr = ""

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env")
            return _Proc()

        monkeypatch.setattr(real_subprocess, "run", fake_run)
        backend = vb.RealSenseVoiceBackend(model_path=model, binary=binary)
        backend._transcribe_binary(b"RIFFfake")
        return captured

    def test_secrets_are_absent_from_child_env(self, monkeypatch, tmp_path):
        env = self._run_and_capture(monkeypatch, tmp_path)["env"]
        assert env is not None, "subprocess.run was called without env=, leaking ambient secrets"
        leaked = sorted(k for k in self.SECRETS if k in env)
        assert leaked == [], f"secrets leaked to child: {leaked}"

    def test_child_env_is_minimal_allowlist(self, monkeypatch, tmp_path):
        env = self._run_and_capture(monkeypatch, tmp_path)["env"]
        # Only the allowlist and the LC_* locale family may survive.
        unexpected = sorted(k for k in env if k not in vb._CHILD_ENV_KEYS and not k.startswith("LC_"))
        assert unexpected == [], f"unexpected vars in child env: {unexpected}"

    def test_matches_the_shared_scrubber(self, monkeypatch, tmp_path):
        """One definition of "safe child env": delegate to landlock_policy."""
        from celina_pkg import landlock_policy

        env = self._run_and_capture(monkeypatch, tmp_path)["env"]
        assert env == landlock_policy.scrubbed_child_env()

    def test_path_still_present_so_binary_can_locate_helpers(self, monkeypatch, tmp_path):
        """Scrubbing must not break the child: PATH has to survive."""
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        env = self._run_and_capture(monkeypatch, tmp_path)["env"]
        assert env.get("PATH") == "/usr/bin:/bin"


class TestJsonFlag:
    """The triple-hyphen typo meant every real transcription failed at json.loads."""

    def _argv(self, monkeypatch, tmp_path):
        binary = tmp_path / "sensevoice"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)
        captured: dict[str, object] = {}

        import subprocess as real_subprocess

        class _Proc:
            returncode = 0
            stdout = '{"text": "hi", "language": "en", "emotion": "<|NEUTRAL|>", "events": []}'
            stderr = ""

        monkeypatch.setattr(real_subprocess, "run", lambda cmd, **kw: (captured.update(cmd=cmd), _Proc())[1])
        vb.RealSenseVoiceBackend(model_path=model, binary=binary)._transcribe_binary(b"RIFFfake")
        return captured["cmd"]

    def test_uses_double_hyphen_json(self, monkeypatch, tmp_path):
        argv = self._argv(monkeypatch, tmp_path)
        assert "--json" in argv, f"--json missing from {argv}"

    def test_triple_hyphen_typo_is_gone(self, monkeypatch, tmp_path):
        argv = self._argv(monkeypatch, tmp_path)
        assert "---json" not in argv, f"triple-hyphen typo still present: {argv}"

    def test_no_other_flag_has_a_triple_hyphen(self, monkeypatch, tmp_path):
        offenders = [a for a in self._argv(monkeypatch, tmp_path) if a.startswith("---")]
        assert offenders == [], f"malformed flags: {offenders}"


def test_sensevoice_timeout_is_reported_as_model_unavailable(monkeypatch, tmp_path):
    """A hung voice child is converted to a bounded, honest backend failure."""
    import subprocess

    binary = tmp_path / "sensevoice"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x" * 16)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired(kwargs.get("timeout", 0), args[0])
        ),
    )

    with pytest.raises(vb.ModelNotAvailable, match="timed out"):
        vb.RealSenseVoiceBackend(model_path=model, binary=binary)._transcribe_binary(b"RIFFfake")
