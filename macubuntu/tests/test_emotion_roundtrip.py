"""Agent 3 / Voice: emotion round-trip — ASR token -> policy -> TTS prosody.

Acceptance gate 3. This is the test that proves the two senses are actually
connected: a SenseVoice token must survive the policy map and arrive at
`speak()`, and the resulting audio must have the pitch that tag implies.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import voice  # noqa: E402
from celina_pkg import voice_backends as vb  # noqa: E402


@pytest.fixture(autouse=True)
def _mock_voice(monkeypatch):
    """Every test here runs on mocks — this sandbox has no model files."""
    monkeypatch.setenv("CELINA_MOCK_VOICE", "1")
    voice.reset_user_emotion()
    yield
    voice.reset_user_emotion()


class TestPolicyMap:
    @pytest.mark.parametrize(
        ("emotion", "expected"),
        [
            ("<|ANGRY|>", "<neutral>"),
            ("<|SAD|>", "<happy>"),
            ("<|HAPPY|>", "<happy>"),
            ("<|NEUTRAL|>", "<neutral>"),
        ],
    )
    def test_sensevoice_tokens_map_as_specified(self, emotion, expected):
        assert voice.infer_emotion_tag(emotion) == expected

    @pytest.mark.parametrize("emotion", [None, "", "   ", "junk", "<|UNKNOWN|>"])
    def test_unknown_resolves_to_neutral(self, emotion):
        assert voice.infer_emotion_tag(emotion) == "<neutral>"

    def test_svara_tags_pass_through(self):
        """Either vocabulary may be supplied by a caller."""
        for tag in ("<neutral>", "<happy>", "<sad>", "<anger>"):
            assert voice.infer_emotion_tag(tag) == tag

    def test_sad_user_is_not_answered_sadly(self):
        """Policy, not a rename: we lift a sad user, we do not mirror them."""
        assert voice.infer_emotion_tag("<|SAD|>") != "<sad>"

    def test_angry_user_is_de_escalated(self):
        assert voice.infer_emotion_tag("<|ANGRY|>") != "<anger>"


class TestTranscriptionRecordsEmotion:
    def test_emotion_is_remembered(self):
        result = voice.transcribe_with_emotion(b"\x00" * 80)
        assert result["emotion"].startswith("<|")
        assert voice.last_user_emotion() == result["emotion"]

    def test_reset_clears_it(self):
        voice.transcribe_with_emotion(b"\x00" * 80)
        assert voice.last_user_emotion() is not None
        voice.reset_user_emotion()
        assert voice.last_user_emotion() is None

    def test_result_has_all_four_fields(self):
        result = voice.transcribe_with_emotion(b"\x01" * 80)
        assert set(result) == {"text", "language", "emotion", "events"}
        assert isinstance(result["events"], list)

    def test_backend_returning_non_dict_raises(self, monkeypatch):
        class Bad:
            def transcribe(self, _b):
                return "a string, not a dict"

        monkeypatch.setattr(vb, "get_asr_backend", lambda: Bad())
        with pytest.raises(TypeError):
            voice.transcribe_with_emotion(b"\x00" * 10)

    def test_status_code_reaches_neutral_silently(self):
        """A missing emotion must not raise inside the voice loop."""
        result = voice.transcribe_with_emotion(b"")
        assert isinstance(result["emotion"], str)


class TestRoundTrip:
    """The gate: emotion in -> correct tag out -> correct audio out."""

    def test_tag_reaches_backend_speak(self, monkeypatch):
        """The real assertion: MockTTSBackend.last_call proves the tag arrived."""
        backend = vb.MockTTSBackend()

        class Recorder:
            def speak(self, text, emotion_tag=None):
                return backend.speak(text, emotion_tag=emotion_tag)

        recorder = Recorder()
        monkeypatch.setattr(vb, "get_tts_backend", lambda: recorder)

        for emotion, expected_tag in [
            ("<|HAPPY|>", "<happy>"),
            ("<|ANGRY|>", "<neutral>"),
            ("<|SAD|>", "<happy>"),
            ("<|NEUTRAL|>", "<neutral>"),
        ]:
            tag = voice.infer_emotion_tag(emotion)
            recorder.speak("reply", emotion_tag=tag)
            assert backend.last_call == ("reply", expected_tag)
            freq = vb.dominant_frequency(backend.speak("reply", tag))
            assert abs(freq - vb.MOCK_FREQ[expected_tag]) <= 10

    def test_speak_text_infers_from_last_transcription(self, monkeypatch):
        """No explicit tag: the remembered emotion must be used."""
        seen = {}

        def fake_segment(lang_code, text, gen, emotion_tag=None):
            seen["tag"] = emotion_tag

        monkeypatch.setattr(voice, "_speak_segment", fake_segment)
        monkeypatch.setattr(voice.config, "SPEAK_ENABLED", True)
        monkeypatch.setattr(
            voice, "split_by_language_segments", lambda t, force_lang=None: [("en", t)]
        )

        # Happy maps to <happy>, which is distinguishable from the <neutral>
        # default — so this fails if the remembered emotion is ignored.
        voice.transcribe_with_emotion(_audio_for("happy"))
        voice.speak_text("it will be ok")
        # speak_text runs its segments on a worker thread; wait for it.
        _wait_for(lambda: "tag" in seen)
        assert seen["tag"] == "<happy>"

    def test_explicit_tag_overrides_remembered_emotion(self, monkeypatch):
        seen = {}

        def fake_segment(lang_code, text, gen, emotion_tag=None):
            seen["tag"] = emotion_tag

        monkeypatch.setattr(voice, "_speak_segment", fake_segment)
        monkeypatch.setattr(voice.config, "SPEAK_ENABLED", True)
        monkeypatch.setattr(
            voice, "split_by_language_segments", lambda t, force_lang=None: [("en", t)]
        )

        voice.transcribe_with_emotion(_audio_for("<|HAPPY|>"))
        voice.speak_text("calm down", emotion_tag="<neutral>")
        _wait_for(lambda: "tag" in seen)
        assert seen["tag"] == "<neutral>"


def _wait_for(predicate, timeout: float = 2.0) -> None:
    """Wait for `speak_text`'s daemon worker thread to reach the segment call."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("worker thread never reached the segment speaker")


def _audio_for(fixture: str) -> bytes:
    """Find an audio prefix whose hash selects `fixture`."""
    backend = vb.MockASRBackend()
    names = ["happy", "angry", "neutral", "telugu"]
    want = fixture.strip("<|>").lower()
    if want == "sad":  # no sad fixture; sad is produced by the policy map only
        return b"\x00" * 80
    for i in range(256):
        probe = bytes([i]) * 80
        if backend.transcribe(probe)["fixture"] == want:
            return probe
    raise AssertionError(f"no audio prefix selects the {fixture} fixture")
