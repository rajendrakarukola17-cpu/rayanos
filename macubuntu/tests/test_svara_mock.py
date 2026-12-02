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
