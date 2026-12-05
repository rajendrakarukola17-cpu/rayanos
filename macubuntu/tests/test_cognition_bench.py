"""Tests for Cognition Bench modules: WorldModel, ReAcTree, CausalDebate,
TheoryOfMind, EvolutionDaemon, EmbodiedCoordinator, NarrativeAgent.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from celina_pkg.causal_debate import CausalDebate
from celina_pkg.embodied import EmbodiedCoordinator
from celina_pkg.evolution_daemon import Change, EvolutionDaemon
from celina_pkg.narrative import NarrativeAgent
from celina_pkg.planner import ReAcTree, TreeNode
from celina_pkg.tom_agent import TheoryOfMind
from celina_pkg.world_model import WorldModel

# ===========================================================================
# 1. WorldModel
# ===========================================================================


def test_world_model_fallback_returns_state_and_zero_surprise() -> None:
    wm = WorldModel()
    state = {"step": 1, "goal": "backup"}
    next_state, surprise = wm.predict(state, "read_file /tmp/a")
    assert next_state == state
    assert next_state is not state  # defensive copy
    assert surprise == 0.0
    assert 0.0 <= surprise <= 1.0


def test_world_model_backend_clamps_surprise_range() -> None:
    wm_high = WorldModel(backend=lambda s, a: ({**s, "last": a}, 1.9))
    nxt, surprise = wm_high.predict({"k": 1}, "risky_op")
    assert nxt["last"] == "risky_op"
    assert surprise == 1.0
    assert wm_high.is_real is True

    wm_low = WorldModel(backend=lambda s, a: (s, -0.4))
    _, surprise_low = wm_low.predict({}, "noop")
    assert surprise_low == 0.0


def test_world_model_handles_non_dict_state_gracefully() -> None:
    wm = WorldModel()
    nxt, surprise = wm.predict(None, "status_check")  # type: ignore[arg-type]
    assert nxt == {}
    assert surprise == 0.0


# ===========================================================================
# 2. ReAcTree (planner/reactree.py, re-exported via celina_pkg.planner)
# ===========================================================================


def test_reactree_builds_pure_tree_from_skeleton() -> None:
    planner = ReAcTree()
    briefing = {
        "user_input": "Audit code and run SQL query",
        "task_shape": "multi_step_planning",
        "draft_plan_skeleton": [
            "check status of service",
            "write python function to parse logs",
            "run SELECT count(*) from events sql",
        ],
    }
    tree = planner.build(briefing)
    assert isinstance(tree, TreeNode)
    assert tree.assignee == "main_brain"
    assert tree.status == "pending"
    assert len(tree.children) == 3
    assert tree.children[0].assignee == "gear05"
    assert tree.children[1].assignee == "coder"
    assert tree.children[2].assignee == "sql"
    d = tree.to_dict()
    assert set(d.keys()) == {"subgoal", "assignee", "children", "status"}
    assert len(d["children"]) == 3


@pytest.mark.parametrize(
    ("user_input", "expected_count"),
    [
        ("read_file config.yaml and then implement python parser", 2),
        ("1. check status\n2. calculate equation\n3. translate output", 3),
        ("single simple goal", 0),
    ],
)
def test_reactree_decomposes_multi_step_inputs(user_input: str, expected_count: int) -> None:
    tree = ReAcTree().build({"user_input": user_input, "task_shape": "multi_step_planning"})
    assert len(tree.children) == expected_count
    for child in tree.children:
        assert child.status == "pending"
        assert child.assignee in {
            "main_brain",
            "gear05",
            "coder",
            "debugger",
            "sql",
            "math",
            "translate",
            "extract",
        }


def test_reactree_assigns_gear05_for_short_shapes() -> None:
    tree = ReAcTree().build({"user_input": "hi", "task_shape": "short_gen"})
    assert tree.assignee == "gear05"


def test_reactree_respects_specialist_hint() -> None:
    tree = ReAcTree().build(
        {
            "user_input": "step one; step two",
            "task_shape": "general",
            "specialist_hint": "vision",
        }
    )
    assert all(c.assignee == "vision" for c in tree.children)


# ===========================================================================
# 3. CausalDebate
# ===========================================================================


def test_causal_debate_fallback_never_invents_counterfactual() -> None:
    debate = CausalDebate()
    res = debate.check("X causes Y", {})
    assert res["claim"] == "X causes Y"
    assert res["confidence"] == 0.5
    assert res["counterfactual"] is None


def test_causal_debate_8gb_runs_sequential_and_sleeps_main_brain() -> None:
    events: list[str] = []

    class FakeBrain:
        def __init__(self) -> None:
            self.loaded = True

        def is_loaded(self) -> bool:
            return self.loaded

        def sleep(self) -> bool:
            events.append("sleep")
            self.loaded = False
            return True

        def wake(self) -> None:
            events.append("wake")
            self.loaded = True

    def pro(claim: str, ctx: dict) -> dict:
        events.append("pro")
        return {"confidence": 0.9}

    def opp(claim: str, ctx: dict) -> dict:
        events.append("opp")
        return {"confidence": 0.2, "counterfactual": "If X were absent, Y still occurs"}

    brain = FakeBrain()
    res = CausalDebate(proponent=pro, opponent=opp).check(
        "X causes Y",
        {"available_ram_gb": 6.0, "main_brain": brain},
    )
    assert events == ["sleep", "pro", "opp", "wake"]
    assert res["mode"] == "sequential"
    assert res["counterfactual"] == "If X were absent, Y still occurs"
    assert 0.0 <= res["confidence"] <= 1.0


def test_causal_debate_never_runs_when_brain_fails_to_sleep() -> None:
    events = []

    class Brain:
        def is_loaded(self):
            return True

        def sleep(self):
            events.append("sleep")
            return False

        def wake(self):
            events.append("wake")

    def debater(_claim, _ctx):
        events.append("debater")
        return {"confidence": 0.8}

    result = CausalDebate(proponent=debater, opponent=debater).check(
        "X causes Y", {"available_ram_gb": 2.0, "main_brain": Brain()}
    )
    assert events == ["sleep"]
    assert result == {"claim": "X causes Y", "confidence": 0.5, "counterfactual": None}


def test_causal_debate_16gb_runs_parallel() -> None:
    barrier = threading.Barrier(2, timeout=2.0)

    def pro(claim: str, ctx: dict) -> dict:
        barrier.wait()
        return {"confidence": 0.8}

    def opp(claim: str, ctx: dict) -> dict:
        barrier.wait()
        return {"confidence": 0.3, "counterfactual": "Alternative cause Z"}

    res = CausalDebate(proponent=pro, opponent=opp).check(
        "A leads to B",
        {"available_ram_gb": 16.0},
    )
    assert res["mode"] == "parallel"
    assert res["counterfactual"] == "Alternative cause Z"
    assert res["confidence"] == pytest.approx(0.75, abs=1e-3)


def test_causal_debate_exception_degrades_honestly() -> None:
    def boom(*a):
        raise RuntimeError("model failed")

    res = CausalDebate(proponent=boom, opponent=boom).check("claim", {"available_ram_gb": 16.0})
    assert res == {"claim": "claim", "confidence": 0.5, "counterfactual": None}


# ===========================================================================
# 4. TheoryOfMind
# ===========================================================================


def test_tom_fallback_returns_all_none() -> None:
    tom = TheoryOfMind()
    res = tom.infer("Why is my build failing?", {})
    assert res == {"belief": None, "intent": None, "knowledge_gap": None}


def test_tom_with_backend_returns_structured_fields() -> None:
    tom = TheoryOfMind(
        backend=lambda text, ctx: {
            "belief": "User assumes Python 3.12 is installed",
            "intent": "Fix CI import failure",
            "knowledge_gap": "System python is 3.11",
        }
    )
    res = tom.infer("fix imports", {"tier": "8GB"})
    assert res["belief"] == "User assumes Python 3.12 is installed"
    assert res["intent"] == "Fix CI import failure"
    assert res["knowledge_gap"] == "System python is 3.11"


def test_tom_backend_exception_degrades_to_all_none() -> None:
    tom = TheoryOfMind(backend=lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert tom.infer("hello", {}) == {"belief": None, "intent": None, "knowledge_gap": None}


# ===========================================================================
# 5. EvolutionDaemon
# ===========================================================================


@pytest.mark.parametrize("hour", [0, 1, 4, 9, 12, 17, 23])
def test_evolution_daemon_never_runs_outside_2_to_4_am(hour: int) -> None:
    entries = [{"skill": "pdf_parse", "status": "error", "error": "timeout"}] * 5
    daemon = EvolutionDaemon(min_failures=2)
    result = daemon.run_nightly(now=datetime(2026, 12, 3, hour, 30), entries=entries)
    assert result == []


@pytest.mark.parametrize("hour", [2, 3])
def test_evolution_daemon_runs_inside_2_to_4_am_and_proposes_changes(
    hour: int, tmp_path: Path
) -> None:
    log_file = tmp_path / "request_log.jsonl"
    rows = [
        {"skill": "calendar_sync", "status": "error", "error": "rate_limit"},
        {"skill": "calendar_sync", "status": "error", "error": "rate_limit"},
        {"skill": "calendar_sync", "status": "failed", "error": "rate_limit"},
        {"skill": "weather_check", "status": "error", "error": "dns"},
        {"skill": "weather_check", "status": "ok"},
    ]
    log_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    daemon = EvolutionDaemon(request_log_path=log_file, min_failures=3)
    changes = daemon.run_nightly(now=datetime(2026, 12, 3, hour, 15))
    assert len(changes) == 1
    assert isinstance(changes[0], Change)
    assert changes[0].skill_name == "calendar_sync"
    assert changes[0].failure_count == 3
    assert changes[0].safety_passed is True


def test_evolution_daemon_blocks_proposals_failing_safety_gate() -> None:
    entries = [{"skill": "shell_helper", "status": "error", "error": "bad_arg"}] * 4
    daemon = EvolutionDaemon(min_failures=3, safety_test_fn=lambda _c: False)
    changes = daemon.run_nightly(now=datetime(2026, 12, 3, 2, 0), entries=entries)
    assert changes == []


def test_evolution_daemon_schedule_handles_missing_apscheduler() -> None:
    daemon = EvolutionDaemon()
    sched = daemon.schedule()
    # Either APScheduler is installed (returns scheduler) or absent (returns None)
    assert sched is None or hasattr(sched, "add_job")


# ===========================================================================
# 6. EmbodiedCoordinator
# ===========================================================================


def test_embodied_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CELINA_EMBODIED", raising=False)
    coord = EmbodiedCoordinator(
        executor=lambda step: {"success": True, "screenshot_after": "/tmp/s.png"}
    )
    res = coord.execute({"action": "click"}, briefing={"task_shape": "gui_automation"})
    assert res == {"success": False, "screenshot_after": None, "error": "embodied_disabled"}


def test_embodied_rejects_non_gui_task_shape_even_when_env_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CELINA_EMBODIED", "1")
    coord = EmbodiedCoordinator(executor=lambda step: {"success": True})
    res = coord.execute({"action": "click"}, briefing={"task_shape": "coding"})
    assert res["success"] is False
    assert str(res["error"]).startswith("wrong_task_shape")


def test_embodied_executes_when_both_guards_satisfied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELINA_EMBODIED", "1")
    seen: list[dict] = []

    def fake_exec(step: dict) -> dict:
        seen.append(step)
        return {"success": True, "screenshot_after": "/tmp/after.png", "error": None}

    coord = EmbodiedCoordinator(executor=fake_exec)
    res = coord.execute({"action": "click", "target": "Save"}, {"task_shape": "gui_automation"})
    assert seen == [{"action": "click", "target": "Save"}]
    assert res == {"success": True, "screenshot_after": "/tmp/after.png", "error": None}


def test_embodied_fails_closed_without_gui_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELINA_EMBODIED", "1")
    coord = EmbodiedCoordinator()
    res = coord.execute({"action": "click"}, {"task_shape": "gui_automation"})
    assert res == {"success": False, "screenshot_after": None, "error": "no_gui_backend_attached"}


# ===========================================================================
# 7. NarrativeAgent
# ===========================================================================


def test_narrative_fallback_returns_prompt_unchanged() -> None:
    agent = NarrativeAgent()
    assert agent.craft("Once upon a time", "warm") == "Once upon a time"


def test_narrative_ignores_non_creative_task_shape() -> None:
    called: list[str] = []
    agent = NarrativeAgent(backend=lambda p, t: called.append(p) or f"[{t}] {p}")
    out = agent.craft("Write SQL query", "formal", briefing={"task_shape": "sql"})
    assert called == []
    assert out == "Write SQL query"


def test_narrative_crafts_when_creative_and_backed() -> None:
    agent = NarrativeAgent(backend=lambda p, t: f"({t}) {p} — crafted")
    out = agent.craft("A rainy morning", "poetic", briefing={"task_shape": "creative"})
    assert out == "(poetic) A rainy morning — crafted"
    assert time.monotonic() >= 0


@pytest.mark.parametrize(
    ("tone", "prompt"),
    [
        ("warm", "Welcome home"),
        ("dramatic", "The lights went out"),
        ("humorous", "A bug walks into production"),
        ("concise", "Summary of events"),
        ("neutral", "A simple note"),
    ],
)
def test_narrative_passes_tone_to_backend(tone: str, prompt: str) -> None:
    received: list[tuple[str, str]] = []

    def backend(p: str, t: str) -> str:
        received.append((p, t))
        return f"{t}:{p}"

    agent = NarrativeAgent(backend=backend)
    assert agent.craft(prompt, tone, briefing={"task_shape": "creative"}) == f"{tone}:{prompt}"
    assert received == [(prompt, tone)]


def test_narrative_backend_exception_returns_original_prompt() -> None:
    agent = NarrativeAgent(backend=lambda _p, _t: (_ for _ in ()).throw(ValueError("bad model")))
    assert agent.craft("keep this", "warm", briefing={"task_shape": "creative"}) == "keep this"


def test_narrative_empty_prompt_returns_empty_string() -> None:
    called: list[str] = []
    agent = NarrativeAgent(backend=lambda p, _t: called.append(p) or "x")
    assert agent.craft("", "warm", briefing={"task_shape": "creative"}) == ""
    assert called == []


# ===========================================================================
# 8. Extended edge-case coverage across all 7 bench modules
# ===========================================================================


@pytest.mark.parametrize("shape", ["coding", "debug", "math", "data", "vision", "ocr", "translate"])
def test_reactree_maps_all_standard_shapes(shape: str) -> None:
    tree = ReAcTree().build({"user_input": "do task", "task_shape": shape})
    assert tree.assignee != "main_brain"
    assert tree.status == "pending"


@pytest.mark.parametrize(
    ("step_text", "expected"),
    [
        ("investigate python traceback in handler", "debugger"),
        ("run SELECT id from orders sql query", "sql"),
        ("refactor function in python module", "coder"),
        ("solve integral equation for x", "math"),
        ("translate greeting to spanish", "translate"),
        ("extract structured json from receipt", "extract"),
        ("status_check on service", "gear05"),
    ],
)
def test_reactree_infers_step_assignee_from_keywords(step_text: str, expected: str) -> None:
    tree = ReAcTree().build(
        {"user_input": "workflow", "task_shape": "general", "draft_plan_skeleton": [step_text]}
    )
    assert len(tree.children) == 1
    assert tree.children[0].assignee == expected


def test_reactree_handles_empty_and_non_dict_briefings() -> None:
    tree_empty = ReAcTree().build({})
    assert tree_empty.subgoal == "unspecified goal"
    assert tree_empty.assignee == "main_brain"
    assert tree_empty.children == []

    tree_bad = ReAcTree().build(None)  # type: ignore[arg-type]
    assert tree_bad.subgoal == "unspecified goal"


def test_world_model_backend_non_dict_return_preserved_safely() -> None:
    wm = WorldModel(backend=lambda _s, _a: ("not-a-dict", 0.42))
    nxt, surprise = wm.predict({"x": 1}, "step")
    assert nxt == {"x": 1}
    assert surprise == pytest.approx(0.42)


@pytest.mark.parametrize(
    "avail_ram,expected_mode",
    [
        (4.0, "sequential"),
        (8.0, "sequential"),
        (11.9, "sequential"),
        (12.0, "parallel"),
        (16.0, "parallel"),
        (32.0, "parallel"),
    ],
)
def test_causal_debate_ram_threshold_selects_mode(avail_ram: float, expected_mode: str) -> None:
    res = CausalDebate(
        proponent=lambda c, ctx: {"confidence": 0.7},
        opponent=lambda c, ctx: {"confidence": 0.3, "counterfactual": "alt"},
    ).check("A causes B", {"available_ram_gb": avail_ram})
    assert res["mode"] == expected_mode


def test_causal_debate_wakes_main_brain_even_when_debater_raises() -> None:
    events: list[str] = []

    class Brain:
        def is_loaded(self) -> bool:
            return True

        def sleep(self) -> bool:
            events.append("sleep")
            return True

        def wake(self) -> None:
            events.append("wake")

    def boom(_c, _ctx):
        raise RuntimeError("oom")

    res = CausalDebate(proponent=boom, opponent=boom).check(
        "claim", {"available_ram_gb": 6.0, "main_brain": Brain()}
    )
    assert events == ["sleep", "wake"]
    assert res["counterfactual"] is None


def test_tom_empty_or_whitespace_input_does_not_call_backend() -> None:
    called: list[str] = []
    tom = TheoryOfMind(backend=lambda t, _c: called.append(t) or {"intent": "x"})
    assert tom.infer("", {}) == {"belief": None, "intent": None, "knowledge_gap": None}
    assert tom.infer("   ", {}) == {"belief": None, "intent": None, "knowledge_gap": None}
    assert called == []


def test_tom_partial_backend_fields_preserve_none() -> None:
    tom = TheoryOfMind(backend=lambda _t, _c: {"intent": "debug"})
    res = tom.infer("my script broke", {})
    assert res == {"belief": None, "intent": "debug", "knowledge_gap": None}


def test_evolution_daemon_ignores_malformed_jsonl_lines(tmp_path: Path) -> None:
    log_file = tmp_path / "broken.jsonl"
    log_file.write_text(
        "not json\n"
        '{"skill": "ocr", "status": "error", "error": "oom"}\n'
        "[1, 2, 3]\n"
        '{"skill": "ocr", "status": "error", "error": "oom"}\n'
        '{"skill": "ocr", "status": "timeout", "error": "oom"}\n',
        encoding="utf-8",
    )
    daemon = EvolutionDaemon(request_log_path=log_file, min_failures=3)
    changes = daemon.run_nightly(now=datetime(2026, 12, 3, 2, 45))
    assert len(changes) == 1
    assert changes[0].skill_name == "ocr"


def test_evolution_daemon_missing_log_file_returns_empty(tmp_path: Path) -> None:
    daemon = EvolutionDaemon(request_log_path=tmp_path / "does_not_exist.jsonl")
    assert daemon.run_nightly(now=datetime(2026, 12, 3, 3, 0)) == []


def test_evolution_daemon_safety_gate_exception_blocks_proposal() -> None:
    entries = [{"skill": "s1", "status": "error", "error": "e"}] * 4
    daemon = EvolutionDaemon(
        min_failures=3,
        safety_test_fn=lambda _c: (_ for _ in ()).throw(RuntimeError("gate crash")),
    )
    assert daemon.run_nightly(now=datetime(2026, 12, 3, 2, 0), entries=entries) == []


def test_embodied_handles_empty_step_and_executor_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CELINA_EMBODIED", "1")
    coord_empty = EmbodiedCoordinator(executor=lambda _s: {"success": True})
    assert coord_empty.execute({}, {"task_shape": "gui_automation"})["error"] == "invalid_step"

    coord_err = EmbodiedCoordinator(
        executor=lambda _s: (_ for _ in ()).throw(TimeoutError("display frozen"))
    )
    res = coord_err.execute({"action": "click"}, {"task_shape": "gui_automation"})
    assert res["success"] is False
    assert res["error"] == "executor_error:TimeoutError"
