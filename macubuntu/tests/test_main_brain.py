"""Agent 4: tier-aware Main Brain loading and its honest failure path."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import main_brain as mb  # noqa: E402


# -- tier mapping ------------------------------------------------------------


@pytest.mark.parametrize("tier", ["8GB", "16GB", "32GB"])
def test_each_known_tier_maps_to_a_model_and_a_keep_alive(tier):
    brain = mb.MainBrain(tier)
    assert brain.tier == tier
    assert brain.model_path.endswith(".gguf")
    assert isinstance(brain.keep_alive, int)


def test_tiers_get_different_models():
    """If two tiers shared a model the tier distinction would be decorative."""
    paths = {t: mb.MainBrain(t).model_path for t in ("8GB", "16GB", "32GB")}
    assert len(set(paths.values())) == 3


def test_eight_gb_tier_unloads_promptly():
    """On 8 GB the Main Brain must not sit resident (keep_alive == 0)."""
    assert mb.MainBrain("8GB").keep_alive == 0


def test_thirty_two_gb_tier_keeps_the_model_resident():
    assert mb.MainBrain("32GB").keep_alive == -1


def test_larger_tier_gets_the_larger_model():
    small = mb.MainBrain("16GB").model_path
    big = mb.MainBrain("32GB").model_path
    assert "32b" in big and "32b" not in small


def test_unknown_tier_falls_back_to_the_safe_tier():
    brain = mb.MainBrain("12GB")
    assert brain.tier == "8GB"


def test_unknown_tier_fallback_is_reported_not_silent():
    """Taking the safe branch silently hides a detect_ram_tier() change."""
    brain = mb.MainBrain("12GB")
    assert brain.tier_was_coerced is True
    assert brain.coercion_note is not None
    assert "12GB" in brain.coercion_note


def test_known_tier_is_not_flagged_as_coerced():
    assert mb.MainBrain("16GB").tier_was_coerced is False
    assert mb.MainBrain("16GB").coercion_note is None


def test_unknown_tier_logs_a_warning(caplog):
    with caplog.at_level("WARNING"):
        mb.MainBrain("banana")
    assert any("unknown RAM tier" in r.message for r in caplog.records)


def test_tier_none_uses_detection(monkeypatch):
    monkeypatch.setattr(mb.llama_server, "detect_ram_tier", lambda: "16GB")
    assert mb.MainBrain().tier == "16GB"


# -- RAM footprint -----------------------------------------------------------


def test_ram_footprint_is_positive_for_every_tier():
    for tier in ("8GB", "16GB", "32GB"):
        assert mb.MainBrain(tier).ram_footprint_gb > 0


def test_ram_footprint_fits_within_its_own_tier():
    assert mb.MainBrain("8GB").ram_footprint_gb < 8.0
    assert mb.MainBrain("16GB").ram_footprint_gb < 16.0
    assert mb.MainBrain("32GB").ram_footprint_gb < 32.0


def test_ram_footprint_is_documented_as_derived_not_measured():
    """The honesty requirement: no invented hardware measurements."""
    doc = mb.MainBrain.ram_footprint_gb.__doc__ or ""
    assert "derived" in doc.lower()


# -- the failure path never invents text ------------------------------------

FIXTURE_BRIEFING = {
    "task_shape": "chat",
    "user_input": "hello",
    "evidence": [],
    "prefetched_tool_results": {},
    "constraints": [],
    "draft_answer_unverified": "",
    "entities": {},
    "language": "en",
    "available_ram_gb": 8.0,
    "user_emotion": None,
}


def test_absent_model_returns_the_agent3_failure_shape():
    """text="", error="model_unavailable" -- never a plausible sentence."""
    resp = mb.MainBrain("8GB").reason(FIXTURE_BRIEFING)
    assert resp.text == ""
    assert resp.error == "model_unavailable"
    assert resp.ok() is False


def test_absent_model_names_the_cause():
    resp = mb.MainBrain("8GB").reason(FIXTURE_BRIEFING)
    assert resp.metadata["reason"] == "model_file_absent"


def test_failure_uses_a_gate_declared_resolved_at():
    resp = mb.MainBrain("8GB").reason(FIXTURE_BRIEFING)
    assert resp.resolved_at == "L4_failed"


def test_failure_metadata_carries_the_tier():
    resp = mb.MainBrain("16GB").reason(FIXTURE_BRIEFING)
    assert resp.metadata["tier"] == "16GB"


def test_reason_never_raises_without_a_model():
    resp = mb.MainBrain("8GB").reason(FIXTURE_BRIEFING)
    assert resp is not None


# -- transport failure handling ---------------------------------------------


class _RunningTransport:
    def running(self):
        return True

    def unload(self):
        pass


class _BoomTransport(_RunningTransport):
    def chat(self, *a, **kw):
        raise RuntimeError("connection refused")


def test_transport_failure_is_reported_not_raised(monkeypatch):
    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(mb, "_resolve_model", lambda p: Path(p))
    monkeypatch.setattr(brain, "_transport", lambda: _BoomTransport())
    resp = brain.reason(FIXTURE_BRIEFING)
    assert resp.text == ""
    assert "chat_failed" in resp.metadata["reason"]


def test_empty_completion_is_a_failure_not_an_empty_answer(monkeypatch):
    """A 200 with no content must not be presented as success."""

    class _Empty(_RunningTransport):
        def chat(self, *a, **kw):
            return {"choices": [{"message": {"content": "   "}}]}

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(mb, "_resolve_model", lambda p: Path(p))
    monkeypatch.setattr(brain, "_transport", lambda: _Empty())
    resp = brain.reason(FIXTURE_BRIEFING)
    assert resp.metadata["reason"] == "empty_completion"


def test_successful_completion_returns_text(monkeypatch):
    class _Ok(_RunningTransport):
        def chat(self, *a, **kw):
            return {"choices": [{"message": {"content": "  the answer  "}}]}

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(mb, "_resolve_model", lambda p: Path(p))
    monkeypatch.setattr(brain, "_transport", lambda: _Ok())
    resp = brain.reason(FIXTURE_BRIEFING)
    assert resp.text == "the answer"
    assert resp.resolved_at == "L4_mainbrain"
    assert resp.ok()


def test_model_unavailable_exception_is_caught(monkeypatch):
    class _Unavail(_RunningTransport):
        def chat(self, *a, **kw):
            raise mb.ModelUnavailable("gguf is corrupt")

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(mb, "_resolve_model", lambda p: Path(p))
    monkeypatch.setattr(brain, "_transport", lambda: _Unavail())
    resp = brain.reason(FIXTURE_BRIEFING)
    assert "model_not_available" in resp.metadata["reason"]


def test_emotion_is_carried_through(monkeypatch):
    class _Ok(_RunningTransport):
        def chat(self, *a, **kw):
            return {"choices": [{"message": {"content": "hi"}}]}

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(mb, "_resolve_model", lambda p: Path(p))
    monkeypatch.setattr(brain, "_transport", lambda: _Ok())
    resp = brain.reason(dict(FIXTURE_BRIEFING, user_emotion="sad"))
    assert resp.emotion == "sad"


# -- lifecycle safety --------------------------------------------------------


def test_wake_is_a_noop_when_never_slept():
    """Agent 1's wake() falls back to load(), which spawns a subprocess."""
    brain = mb.MainBrain("8GB")
    brain.wake()
    assert brain._slept_by_us is False


def test_sleep_marks_the_brain_as_slept_by_us(monkeypatch):
    class _Sleeper:
        def sleep(self):
            return True

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(brain, "_transport", lambda: _Sleeper())
    brain.sleep()
    assert brain._slept_by_us is True
    assert brain.is_loaded() is False


def test_wake_after_our_own_sleep_clears_the_flag(monkeypatch):
    class _Cycle:
        def sleep(self):
            return True

        def wake(self):
            return True

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(brain, "_transport", lambda: _Cycle())
    brain.sleep()
    brain.wake()
    assert brain._slept_by_us is False


def test_sleep_failure_does_not_raise(monkeypatch):
    class _Bad:
        def sleep(self):
            raise RuntimeError("cannot sleep")

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(brain, "_transport", lambda: _Bad())
    brain.sleep()  # must not raise
    assert brain.is_loaded() is False


def test_unload_clears_both_flags(monkeypatch):
    class _Cycle:
        def sleep(self):
            return True

        def unload(self):
            return True

    brain = mb.MainBrain("8GB")
    monkeypatch.setattr(brain, "_transport", lambda: _Cycle())
    brain.sleep()
    brain.unload()
    assert brain._loaded is False
    assert brain._slept_by_us is False


# -- model presence detection ------------------------------------------------


def test_model_file_present_is_false_for_a_missing_file():
    assert mb._resolve_model("/nonexistent/model.gguf") is None


def test_model_file_present_is_false_for_an_empty_file(tmp_path):
    empty = tmp_path / "empty.gguf"
    empty.write_bytes(b"")
    assert mb._resolve_model(str(empty)) is None


def test_model_file_present_is_true_for_a_nonempty_file(tmp_path):
    real = tmp_path / "real.gguf"
    real.write_bytes(b"\0" * 16)
    assert mb._resolve_model(str(real)) == real


def test_main_brain_skips_lfs_pointer_and_uses_weights_from_configured_dir(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CELINA_MODELS_DIR", str(tmp_path))
    brain = mb.MainBrain("8GB")
    model = tmp_path / Path(brain.model_path).name
    model.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
    assert brain.reason(FIXTURE_BRIEFING).metadata["reason"] == "model_file_absent"

    model.write_bytes(b"GGUF")
    calls = []

    class Transport(_RunningTransport):
        def running(self):
            return False

        def start_ready(self, path):
            assert path == model
            calls.append("start")

        def chat(self, messages, **kwargs):
            assert kwargs["keep_alive"] == 0
            calls.append("chat")
            return {"choices": [{"message": {"content": "ok"}}]}

        def unload(self):
            calls.append("unload")

    monkeypatch.setattr(brain, "_transport", Transport)
    assert brain.reason(FIXTURE_BRIEFING).ok()
    assert calls == ["start", "chat", "unload"]
    assert not brain.is_loaded()


# -- helpers -----------------------------------------------------------------


def test_extract_text_handles_a_malformed_reply():
    assert mb._extract_text({}) == ""
    assert mb._extract_text({"choices": []}) == ""
    assert mb._extract_text({"choices": [{}]}) == ""


def test_extract_text_strips_whitespace():
    reply = {"choices": [{"message": {"content": "  hi  "}}]}
    assert mb._extract_text(reply) == "hi"


def test_infer_emotion_returns_none_when_absent():
    assert mb._infer_emotion({}) is None


def test_model_unavailable_is_distinct_from_the_voice_subsystem():
    """Importing a voice module to catch our own error would be a bad edge."""
    from celina_pkg import voice_backends

    assert not issubclass(mb.ModelUnavailable, voice_backends.ModelNotAvailable)
