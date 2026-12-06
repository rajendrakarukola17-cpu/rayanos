"""Agent 3 / Voice: MockTTSBackend contract (the speaking side).

The mock emits a real WAV whose pitch encodes the emotion tag. That is the
whole reason it is a *mock* and not a *stub*: acceptance gate 3 requires proof
the tag travelled from the policy map into `speak()`, and a `b""` return value
could not prove anything.
"""

from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import voice_backends as vb  # noqa: E402


@pytest.fixture()
def tts():
    return vb.MockTTSBackend()


class TestWavContract:
    def test_returns_valid_wav_bytes(self, tts):
        data = tts.speak("hello", "<neutral>")
        assert data[:4] == b"RIFF"
        assert data[8:12] == b"WAVE"

    def test_format_is_16khz_mono_16bit(self, tts):
        with wave.open(io.BytesIO(tts.speak("hello", "<neutral>")), "rb") as wf:
            assert wf.getframerate() == 16_000
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2

    def test_approximately_one_second(self, tts):
        with wave.open(io.BytesIO(tts.speak("hello", "<neutral>")), "rb") as wf:
            assert wf.getnframes() == 16_000

    def test_longer_text_does_not_change_duration(self, tts):
        """The mock encodes emotion, not length; tests must not depend on text."""
        short = tts.speak("a", "<happy>")
        assert len(short) == len(tts.speak("a much longer sentence here", "<happy>"))

    def test_rendering_is_deterministic(self, tts):
        assert tts.speak("x", "<sad>") == tts.speak("x", "<sad>")


class TestEmotionPitch:
    @pytest.mark.parametrize("tag", ["<neutral>", "<happy>", "<sad>", "<anger>"])
    def test_pitch_matches_the_table(self, tts, tag):
        measured = vb.dominant_frequency(tts.speak("hi", tag))
        expected = vb.MOCK_FREQ[tag]
        assert abs(measured - expected) <= 10, f"{tag}: {measured:.1f} Hz vs {expected} Hz"

    def test_tags_are_acoustically_distinguishable(self, tts):
        """Every pair must differ by >100 Hz, or the FFT assertion is vacuous."""
        freqs = {tag: vb.dominant_frequency(tts.speak("hi", tag)) for tag in vb.MOCK_FREQ}
        values = sorted(freqs.values())
        for lower, upper in zip(values, values[1:]):
            assert upper - lower > 100, freqs

    def test_none_defaults_to_neutral(self, tts):
        assert not tts.last_call
        tts.speak("hi")
        assert tts.last_call == ("hi", vb.EMOTION_NEUTRAL)

    def test_unknown_tag_falls_back_to_neutral_pitch(self, tts):
        measured = vb.dominant_frequency(tts.speak("hi", "<bewildered>"))
        assert abs(measured - vb.MOCK_FREQ[vb.EMOTION_NEUTRAL]) <= 10

    def test_anger_is_spectrally_rougher(self, tts):
        """The noise term must actually change the waveform, not just sit in a comment."""
        assert tts.speak("hi", "<anger>") != vb.render_sine_wav(
            vb.MOCK_FREQ["<anger>"], noisy=False
        )


class TestLastCall:
    """Acceptance gate 3: the tag must be provably visible after `speak()`."""

    def test_records_text_and_tag(self, tts):
        tts.speak("good morning", "<happy>")
        assert tts.last_call == ("good morning", "<happy>")

    def test_unset_before_any_call(self, tts):
        assert tts.last_call is None

    def test_overwrites_on_each_call(self, tts):
        tts.speak("one", "<happy>")
        tts.speak("two", "<sad>")
        assert tts.last_call == ("two", "<sad>")


class TestDominantFrequency:
    def test_silence_returns_zero(self, tts):
        import struct

        silent = b"".join(struct.pack("<h", 0) for _ in range(1000))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16_000)
            wf.writeframes(silent)
        assert vb.dominant_frequency(buf.getvalue()) == pytest.approx(0.0, abs=1e-6)

    def test_empty_wav_returns_zero(self):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16_000)
            wf.writeframes(b"")
        assert vb.dominant_frequency(buf.getvalue()) == 0.0

    def test_render_is_16khz_by_default(self):
        with wave.open(io.BytesIO(vb.render_sine_wav(440.0)), "rb") as wf:
            assert wf.getframerate() == vb.SAMPLE_RATE


# ---------------------------------------------------------------------------
# Real backend: subprocess invocation contract (issue #106)
# ---------------------------------------------------------------------------


class TestSpeakBinaryEnvScrubbing:
    """svara-tts must not inherit the daemon's API keys or loader vars."""

    SECRETS = {
        "AWS_SECRET_ACCESS_KEY": "AKIA-LEAK",
        "OPENAI_API_KEY": "sk-leak",
        "ANTHROPIC_API_KEY": "sk-ant-leak",
        "GITHUB_TOKEN": "ghp_leak",
        "LD_PRELOAD": "/tmp/evil.so",
        "LD_LIBRARY_PATH": "/tmp/evil",
        "PYTHONPATH": "/tmp/evil",
    }

    def _capture(self, monkeypatch, tmp_path, text="hello<happy>"):
        for k, v in self.SECRETS.items():
            monkeypatch.setenv(k, v)

        binary = tmp_path / "svara"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)

        captured: dict[str, object] = {}
        import subprocess as real_subprocess

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env")
            # The real binary writes the WAV; emulate that so speak() succeeds.
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_bytes(b"RIFFfake")
            return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        monkeypatch.setattr(real_subprocess, "run", fake_run)
        vb.RealSvaraBackend(model_path=model, binary=binary)._speak_binary(text)
        return captured

    def test_secrets_are_absent_from_child_env(self, monkeypatch, tmp_path):
        env = self._capture(monkeypatch, tmp_path)["env"]
        assert env is not None, "subprocess.run called without env=, leaking ambient secrets"
        leaked = sorted(k for k in self.SECRETS if k in env)
        assert leaked == [], f"secrets leaked to child: {leaked}"

    def test_child_env_is_minimal_allowlist(self, monkeypatch, tmp_path):
        env = self._capture(monkeypatch, tmp_path)["env"]
        unexpected = sorted(k for k in env if k not in vb._CHILD_ENV_KEYS and not k.startswith("LC_"))
        assert unexpected == [], f"unexpected vars in child env: {unexpected}"


def test_svara_timeout_is_reported_as_model_unavailable(monkeypatch, tmp_path):
    """A hung TTS child is bounded and reported without leaking a raw timeout."""
    import subprocess

    binary = tmp_path / "svara"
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
        vb.RealSvaraBackend(model_path=model, binary=binary)._speak_binary("hello<happy>")

    def test_matches_the_shared_scrubber(self, monkeypatch, tmp_path):
        from celina_pkg import landlock_policy

        env = self._capture(monkeypatch, tmp_path)["env"]
        assert env == landlock_policy.scrubbed_child_env()


class TestLeadingDashSafety:
    """Free text must never be parsed as another option by the child."""

    def _argv_for(self, monkeypatch, tmp_path, text):
        binary = tmp_path / "svara"
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
        model = tmp_path / "m.gguf"
        model.write_bytes(b"x" * 16)
        captured: dict[str, object] = {}

        import subprocess as real_subprocess

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"RIFFfake")
            return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        monkeypatch.setattr(real_subprocess, "run", fake_run)
        vb.RealSvaraBackend(model_path=model, binary=binary)._speak_binary(text)
        return captured["cmd"]

    def _value_after_t(self, argv):
        return argv[argv.index("-t") + 1]

    def test_normal_text_passes_through_unchanged(self, monkeypatch, tmp_path):
        argv = self._argv_for(monkeypatch, tmp_path, "good morning<happy>")
        assert self._value_after_t(argv) == "good morning<happy>"

    @pytest.mark.parametrize(
        "hostile",
        [
            "--output-file=/etc/passwd",
            "-o /etc/passwd",
            "-rf",
            "--",
            "-",
        ],
    )
    def test_leading_dash_text_is_neutralised(self, monkeypatch, tmp_path, hostile):
        argv = self._argv_for(monkeypatch, tmp_path, hostile)
        value = self._value_after_t(argv)
        assert not value.startswith("-"), f"{hostile!r} still looks like a flag: {value!r}"
        # The payload must survive so the text is still spoken, just inert.
        assert value.strip() == hostile

    def test_no_injected_option_appears_in_argv(self, monkeypatch, tmp_path):
        """A smuggled flag must not become its own argv token."""
        argv = self._argv_for(monkeypatch, tmp_path, "--output-file=/tmp/pwn")
        assert "--output-file=/tmp/pwn" not in argv, f"injected option became a token: {argv}"

    def test_output_path_flag_is_still_ours(self, monkeypatch, tmp_path):
        """The guard must not shift -o/-m into the wrong positions."""
        argv = self._argv_for(monkeypatch, tmp_path, "--evil")
        assert argv.index("-m") == 1
        assert argv.index("-t") == 3
        assert argv.index("-o") == 5
        assert len(argv) == 7

    def test_empty_text_is_safe(self, monkeypatch, tmp_path):
        argv = self._argv_for(monkeypatch, tmp_path, "")
        assert self._value_after_t(argv) == ""
