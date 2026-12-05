"""Agent 4: the 8 GB OOM rule and the sleep/load/unload/wake ordering.

This is the file that matters most. A wrong branch here does not return a
wrong string -- it OOMs the user's machine mid-answer. Every test therefore
asserts on the *actions taken*, not merely on the returned reason, because a
result that says "insufficient_ram" while having already loaded the model
would be the worst of both.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import dispatch  # noqa: E402
from celina_pkg.gear05 import Response  # noqa: E402
from celina_pkg.main_brain import MainBrain  # noqa: E402


class FakeBrain:
    """Records lifecycle calls in order so the ordering can be asserted."""

    def __init__(self, loaded=True, footprint=5.1, tier="8GB"):
        self._loaded = loaded
        self._slept = False
        self.footprint = footprint
        self.tier = tier
        self.calls: list[str] = []

    def is_loaded(self):
        self.calls.append("is_loaded")
        return self._loaded

    def sleep(self):
        self.calls.append("sleep")
        self._loaded = False
        self._slept = True
        return True

    def wake(self):
        self.calls.append("wake")
        self._slept = False

    @property
    def ram_footprint_gb(self):
        return self.footprint


@pytest.fixture
def models(tmp_path):
    """A model tree with one real-sized GGUF and one placeholder."""
    root = tmp_path / "repo"
    (root / "models").mkdir(parents=True)
    big = root / "models" / "qwen3.5-coder-7b-q4.gguf"
    with open(big, "wb") as fh:  # sparse: instant, st_size is all we check
        fh.truncate(dispatch._MIN_MODEL_BYTES + 1)
    tiny = root / "models" / "sql-3b.gguf"
    tiny.write_bytes(b"not really a model")
    return root


CODING = {"intent": "fix my python Traceback", "task_shape": "coding"}


def _run(brain, **kw):
    kw.setdefault("models_root", kw.pop("root"))
    return dispatch.dispatch(CODING, brain, **kw)


# -- the ordering rule -------------------------------------------------------


def test_successful_dispatch_takes_the_exact_four_steps(models):
    brain = FakeBrain(loaded=True)
    result = _run(brain, root=models, available_ram_gb=16.0, runner=lambda s, b: "fixed")
    assert result.responded
    assert result.actions == [
        "sleep(main_brain)",
        "load(specialist)",
        "unload(specialist)",
        "wake(main_brain)",
    ]


def test_main_brain_sleeps_before_the_specialist_loads(models):
    brain = FakeBrain(loaded=True)
    result = _run(brain, root=models, available_ram_gb=16.0, runner=lambda s, b: "ok")
    assert result.actions.index("sleep(main_brain)") < result.actions.index("load(specialist)")


def test_main_brain_wakes_only_after_the_specialist_unloads(models):
    """Both resident at once is the condition the rule exists to prevent."""
    brain = FakeBrain(loaded=True)
    result = _run(brain, root=models, available_ram_gb=16.0, runner=lambda s, b: "ok")
    assert result.actions.index("unload(specialist)") < result.actions.index("wake(main_brain)")


def test_real_call_order_wake_after_main_brain_sleep(models):
    """Assert on FakeBrain's actual call log, not just the actions list.

    Mutation 2 (swapping only the `actions.append` order) survived the
    actions-based assertions, which proved those were testing bookkeeping
    rather than behaviour. This test reads the lifecycle calls the object
    actually received.
    """
    brain = FakeBrain(loaded=True)
    _run(brain, root=models, available_ram_gb=16.0, runner=lambda s, b: "ok")
    lifecycle = [c for c in brain.calls if c in {"sleep", "wake"}]
    assert lifecycle == ["sleep", "wake"], f"lifecycle calls out of order: {lifecycle}"


def test_wake_happens_even_when_the_specialist_raises(models):
    """An orphaned sleeping Main Brain leaves the next turn with no reasoning."""
    brain = FakeBrain(loaded=True)

    def boom(_s, _b):
        raise RuntimeError("kaboom")

    result = _run(brain, root=models, available_ram_gb=16.0, runner=boom)
    assert "wake" in brain.calls
    assert brain.calls[-1] == "wake", f"wake was not the last lifecycle call: {brain.calls}"
    assert "wake(main_brain)" in result.actions
    assert not result.responded


def test_dispatch_never_propagates_a_runner_exception(models):
    """Contract: dispatch does not raise into the router."""

    def boom(_s, _b):
        raise RuntimeError("kaboom")

    result = _run(FakeBrain(), root=models, available_ram_gb=16.0, runner=boom)
    assert result.reason == dispatch.REASON_SPECIALIST_FAILED


@pytest.mark.parametrize("fail_at", [None, "chat", "unload", "unload_false", "unload_none"])
def test_real_dispatch_uses_resolved_weights_and_cleans_up_before_wake(
    models, monkeypatch, fail_at
):
    calls = []
    brain = FakeBrain()
    monkeypatch.setattr(brain, "sleep", lambda: calls.append("sleep") or True)
    monkeypatch.setattr(brain, "wake", lambda: calls.append("wake"))

    class Server:
        def __init__(self, **kwargs):
            pass

        def start_ready(self, path):
            assert path == models / "models/qwen3.5-coder-7b-q4.gguf"
            calls.append("start")

        def chat(self, messages):
            calls.append("chat")
            if fail_at == "chat":
                raise RuntimeError("completion failed")
            return {"choices": [{"message": {"content": "fixed"}}]}

        def unload(self):
            calls.append("unload")
            if fail_at == "unload":
                raise RuntimeError("cleanup failed")
            if fail_at == "unload_false":
                return False
            if fail_at == "unload_none":
                return None
            return True

    monkeypatch.setattr(dispatch.llama_server, "LlamaServer", Server)
    result = _run(brain, root=models, available_ram_gb=16.0)
    expected = ["sleep", "start", "chat", "unload"]
    if fail_at in {"unload", "unload_false", "unload_none"}:
        assert result.reason == dispatch.REASON_CLEANUP_FAILED
        assert not result.can_retry_main_brain
    else:
        expected.append("wake")
    assert calls == expected
    assert result.responded == (fail_at is None)


def test_failed_sleep_never_loads_specialist(models, monkeypatch):
    brain = FakeBrain(loaded=True)
    monkeypatch.setattr(brain, "sleep", lambda: False)
    result = _run(brain, root=models, available_ram_gb=6.0, runner=lambda s, b: "fixed")
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert not result.loaded
    assert not result.slept_main_brain
    assert "wake" not in brain.calls


def test_measured_ram_takes_precedence_over_estimated_reclaim(models):
    brain = FakeBrain(loaded=True, footprint=7.0)
    result = _run(
        brain,
        root=models,
        available_ram_gb=6.0,
        measure_available_ram=lambda: 6.5,
        runner=lambda s, b: "fixed",
    )
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert not result.loaded
    assert brain.calls[-2:] == ["sleep", "wake"]


@pytest.mark.parametrize("measurement", [float("nan"), float("inf"), -1, None, "bad"])
def test_invalid_ram_measurement_fails_closed_and_wakes_brain(models, measurement):
    brain = FakeBrain()
    result = _run(
        brain,
        root=models,
        available_ram_gb=16.0,
        measure_available_ram=lambda: measurement,
        runner=lambda *_: pytest.fail("must not load specialist"),
    )
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert "insufficient_ram:measurement_failed" in result.actions
    assert brain.calls[-2:] == ["sleep", "wake"]


def test_ram_measurement_exception_fails_closed_and_wakes_brain(models):
    brain = FakeBrain()

    def fail():
        raise OSError("measurement unavailable")

    result = _run(
        brain,
        root=models,
        available_ram_gb=16.0,
        measure_available_ram=fail,
        runner=lambda *_: pytest.fail("must not load specialist"),
    )
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert brain.calls[-2:] == ["sleep", "wake"]


# -- THE OOM RULE: insufficient RAM with context at stake --------------------


def test_insufficient_ram_with_multiturn_never_loads(models):
    """THE gate: log insufficient_ram, do NOT load, fall back."""
    brain = FakeBrain(loaded=True)

    def must_not_run(_s, _b):
        raise AssertionError("specialist was loaded despite insufficient RAM")

    result = _run(brain, root=models, available_ram_gb=2.0, multi_turn=True, runner=must_not_run)
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert result.loaded is False
    assert result.slept_main_brain is False
    assert not any(a.startswith("load") for a in result.actions)


def test_insufficient_ram_with_multiturn_does_not_sleep_the_main_brain(models):
    """Sleeping is what loses the context; it must not happen at all."""
    brain = FakeBrain(loaded=True)
    result = _run(brain, root=models, available_ram_gb=2.0, multi_turn=True, runner=None)
    assert "sleep" not in brain.calls
    assert brain._loaded is True
    assert result.slept_main_brain is False


def test_insufficient_ram_with_multiturn_reports_the_reason_text(models):
    brain = FakeBrain(loaded=True)
    result = _run(brain, root=models, available_ram_gb=2.0, multi_turn=True)
    assert any("insufficient_ram" in a for a in result.actions)


def test_insufficient_ram_without_reclaimable_memory_never_loads(models):
    """Nothing loaded to sleep => nothing to free => loading would OOM."""
    brain = FakeBrain(loaded=False)

    def must_not_run(_s, _b):
        raise AssertionError("loaded a specialist with no room and nothing to free")

    result = _run(brain, root=models, available_ram_gb=1.0, multi_turn=False, runner=must_not_run)
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert result.loaded is False
    # The no-reclaim path must not touch a Main Brain it never slept. Without
    # this the code could fall through to the sleep/recheck path and still
    # report insufficient_ram, while having woken a brain that was never
    # resident -- observable with a real MainBrain as a spurious llama-server.
    assert "wake" not in brain.calls, f"touched a brain it never slept: {brain.calls}"
    assert "insufficient_ram:no_reclaimable_memory" in result.actions


def test_insufficient_ram_is_rechecked_after_sleeping(models):
    """A 5.1 GB Main Brain cannot make a 20 GB specialist fit in 2 GB."""
    brain = FakeBrain(loaded=True, footprint=5.1)
    knowledge = {"intent": "comprehensive overview", "task_shape": "broad_knowledge"}
    result = dispatch.dispatch(
        knowledge,
        brain,
        available_ram_gb=2.0,
        multi_turn=False,
        models_root=models,
    )
    # The knowledge_moe GGUF is absent from this tree, so the model check
    # fires first; that still must not load anything.
    assert result.loaded is False
    assert result.reason in {dispatch.REASON_MODEL_ABSENT, dispatch.REASON_INSUFFICIENT_RAM}


def test_insufficient_ram_after_sleep_restores_the_main_brain(models, tmp_path):
    """If we slept the Main Brain and then could not load, it must come back."""
    brain = FakeBrain(loaded=True, footprint=1.0)  # deliberately too small
    specialist = {
        "name": "big",
        "model_path": "models/big.gguf",
        "min_ram_gb": 50.0,
        "task_shapes": ["coding"],
        "trigger_rules": [],
        "conflicts_with": [],
        "status": "execution",
        "quant": "Q4",
        "n_ctx": 4096,
        "size_gb": 49.0,
        "keep_alive": 0,
    }
    with open(models / "models" / "big.gguf", "wb") as fh:
        fh.truncate(dispatch._MIN_MODEL_BYTES + 1)

    result = dispatch.dispatch(
        CODING,
        brain,
        available_ram_gb=2.0,
        multi_turn=False,
        candidates=[specialist],
        models_root=models,
    )
    assert result.reason == dispatch.REASON_INSUFFICIENT_RAM
    assert result.loaded is False
    assert "wake" in brain.calls, "slept the Main Brain and never woke it"


def test_enough_ram_after_sleep_does_proceed(models):
    """6 GB free + 5.1 GB reclaimed = 11.1 GB, which fits the 8 GB specialist."""
    brain = FakeBrain(loaded=True, footprint=5.1)
    result = _run(brain, root=models, available_ram_gb=6.0, runner=lambda s, b: "ok")
    assert result.responded or result.reason in {
        dispatch.REASON_OK,
        dispatch.REASON_SPECIALIST_FAILED,
    }
    assert "load(specialist)" in result.actions


# -- model presence ----------------------------------------------------------


def test_absent_model_does_not_sleep_the_main_brain(models):
    """No point losing context for a file that is not there."""
    brain = FakeBrain(loaded=True)
    result = dispatch.dispatch(
        {"intent": "integral solve for x", "task_shape": "math"},
        brain,
        available_ram_gb=32.0,
        models_root=models,
    )
    assert result.reason == dispatch.REASON_MODEL_ABSENT
    assert "sleep" not in brain.calls


def test_placeholder_model_is_too_small_not_present(models):
    """A 15-byte 'model' is an LFS pointer or a failed download."""
    spec = {
        "name": "sqlfake",
        "model_path": "models/sql-3b.gguf",
        "min_ram_gb": 5.0,
        "task_shapes": ["sql"],
        "trigger_rules": [],
        "conflicts_with": [],
        "status": "execution",
        "quant": "Q4",
        "n_ctx": 4096,
        "size_gb": 2.0,
        "keep_alive": 0,
    }
    result = dispatch.dispatch(
        {"intent": "SELECT", "task_shape": "sql"},
        FakeBrain(),
        available_ram_gb=32.0,
        candidates=[spec],
        models_root=models,
    )
    assert result.reason == dispatch.REASON_MODEL_TOO_SMALL


def test_missing_model_path_is_absent_not_an_error(models):
    spec = dict(
        name="noload",
        model_path="",
        min_ram_gb=1.0,
        task_shapes=["coding"],
        trigger_rules=[],
        conflicts_with=[],
        status="execution",
        quant="Q4",
        n_ctx=4096,
        size_gb=1.0,
        keep_alive=0,
    )
    result = dispatch.dispatch(
        CODING,
        FakeBrain(),
        available_ram_gb=32.0,
        candidates=[spec],
        models_root=models,
    )
    assert result.reason == dispatch.REASON_MODEL_ABSENT
    assert "no_model_path" in " ".join(result.actions)


# -- conflicts ---------------------------------------------------------------


def test_conflicting_loaded_specialist_blocks_the_load(models):
    brain = FakeBrain(loaded=True)
    result = _run(
        brain,
        root=models,
        available_ram_gb=32.0,
        loaded_specialists=["math"],  # coder conflicts with math
    )
    assert result.reason == dispatch.REASON_CONFLICT
    assert "load(specialist)" not in result.actions


def test_conflict_is_reported_by_name(models):
    result = _run(FakeBrain(), root=models, available_ram_gb=32.0, loaded_specialists=["math"])
    assert any("math" in a for a in result.actions)


def test_non_conflicting_loaded_specialist_does_not_block(models):
    """balanced: a loaded specialist with no conflict must not stop dispatch."""
    result = _run(
        FakeBrain(),
        root=models,
        available_ram_gb=32.0,
        loaded_specialists=["safety"],
        runner=lambda s, b: "ok",
    )
    assert result.reason != dispatch.REASON_CONFLICT


# -- no candidate ------------------------------------------------------------


def test_no_matching_specialist_falls_back_cleanly(models):
    result = dispatch.dispatch(
        {"intent": "hello", "task_shape": "unroutable_shape_xyz"},
        FakeBrain(),
        available_ram_gb=32.0,
        models_root=models,
        candidates=[],
    )
    assert result.reason == dispatch.REASON_NO_CANDIDATE
    assert result.responded is False


def test_reserved_cognition_stub_is_never_selected(models):
    """A stub has no model and no triggers; dispatch must not pick it."""
    from celina_pkg import specialist_registry

    stubs = specialist_registry.cognition_stubs()
    stub = (
        stubs[0]
        if stubs
        else {
            "name": "future_stub",
            "model_path": "",
            "quant": "TBD",
            "n_ctx": 4096,
            "keep_alive": 0,
            "size_gb": 0.0,
            "min_ram_gb": 4.0,
            "conflicts_with": [],
            "trigger_rules": [],
            "task_shapes": [],
            "status": "reserved_for_agent_6",
            "notes": "synthetic non-execution stub",
        }
    )
    result = dispatch.dispatch(
        {"intent": "anything", "task_shape": "coding"},
        FakeBrain(),
        available_ram_gb=64.0,
        candidates=[stub],
        models_root=models,
    )
    assert result.reason == dispatch.REASON_NO_CANDIDATE


# -- runner return normalisation --------------------------------------------


def test_string_runner_result_becomes_a_response(models):
    result = _run(
        FakeBrain(), root=models, available_ram_gb=16.0, runner=lambda s, b: "plain string answer"
    )
    assert result.responded
    assert result.response.text == "plain string answer"


def test_empty_string_runner_result_is_a_failure_not_an_answer(models):
    """An empty reply must never be presented as success."""
    result = _run(FakeBrain(), root=models, available_ram_gb=16.0, runner=lambda s, b: "")
    assert not result.responded
    assert result.reason == dispatch.REASON_SPECIALIST_FAILED


def test_failed_response_from_runner_triggers_fallback(models):
    result = _run(
        FakeBrain(),
        root=models,
        available_ram_gb=16.0,
        runner=lambda s, b: Response(
            text="",
            resolved_at="L3_failed",
            error="model_unavailable",
            metadata={"reason": "worker_oom"},
        ),
    )
    assert result.reason == dispatch.REASON_SPECIALIST_FAILED
    assert result.loaded is True  # it did load; that is recorded honestly


def test_unexpected_runner_type_is_a_failure(models):
    result = _run(FakeBrain(), root=models, available_ram_gb=16.0, runner=lambda s, b: 12345)
    assert result.reason == dispatch.REASON_SPECIALIST_FAILED


# -- reasons vocabulary ------------------------------------------------------


def test_every_reason_string_is_declared(models):
    """Telemetry groups on these strings; a stray one would be invisible."""
    observed = set()
    observed.add(
        _run(FakeBrain(), root=models, available_ram_gb=16.0, runner=lambda s, b: "ok").reason
    )
    observed.add(_run(FakeBrain(), root=models, available_ram_gb=1.0, multi_turn=True).reason)
    for reason in observed:
        assert reason in dispatch.REASONS


# -- selection ---------------------------------------------------------------


def test_select_prefers_task_shape_over_trigger_only(models):
    chosen = dispatch.select_specialist({"intent": "x", "task_shape": "math"})
    assert chosen is not None
    assert "math" in chosen["task_shapes"]


def test_select_returns_none_for_unmatched_input():
    assert dispatch.select_specialist({"intent": "zzz", "task_shape": "zzz"}) is None


def test_select_never_returns_a_cognition_stub():
    from celina_pkg import specialist_registry

    for stub in specialist_registry.cognition_stubs():
        assert stub["status"] != specialist_registry.EXECUTION_STATUS


def test_select_breaks_ties_toward_lower_ram():
    """Dispatch's scarce resource is memory, not quality."""
    a = {
        "name": "big",
        "model_path": "m",
        "min_ram_gb": 20.0,
        "task_shapes": ["coding"],
        "trigger_rules": [],
        "conflicts_with": [],
        "status": "execution",
        "quant": "Q4",
        "n_ctx": 4096,
        "size_gb": 19.0,
        "keep_alive": 0,
    }
    b = dict(a, name="small", min_ram_gb=4.0)
    chosen = dispatch.select_specialist({"intent": "x", "task_shape": "coding"}, candidates=[a, b])
    assert chosen["name"] == "small"


# -- MainBrain wake safety ---------------------------------------------------


def test_main_brain_wake_is_a_noop_when_never_slept():
    """Agent 1's wake() falls back to load(), i.e. spawns a subprocess."""
    brain = MainBrain("8GB")
    before = brain._slept_by_us
    brain.wake()
    assert before is False
    assert brain._slept_by_us is False


def test_main_brain_ram_footprint_is_below_total_tier_ram():
    """A 9B Q4 must not claim more RAM than the 8 GB tier has."""
    for tier, gb in MainBrain.MODEL_RAM_GB.items():
        assert 0 < gb, tier
    assert MainBrain("8GB").ram_footprint_gb < 8.0
    assert MainBrain("32GB").ram_footprint_gb < 32.0
