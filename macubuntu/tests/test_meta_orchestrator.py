"""Tests for MetaOrchestrator + CELINA_ESCALATION=orchestrator wiring."""

from __future__ import annotations

import logging
import os

import pytest

from celina_pkg import gear05
from celina_pkg import router as R
from celina_pkg.causal_debate import CausalDebate
from celina_pkg.dispatch import DispatchResult
from celina_pkg.meta_orchestrator import MetaOrchestrator
from celina_pkg.narrative import NarrativeAgent
from celina_pkg.symbolic_verifier import SymbolicVerifier
from celina_pkg.tom_agent import TheoryOfMind
from celina_pkg.world_model import WorldModel


class _FakeBrain:
    def __init__(self, reply: str = "MainBrain orchestrated answer", *, ok: bool = True) -> None:
        self.reply = reply
        self.ok = ok
        self.calls: list[dict] = []

    def reason(self, briefing: dict) -> gear05.Response:
        self.calls.append(briefing)
        if not self.ok:
            return gear05.Response(text="", resolved_at="L4_failed", error="model_unavailable")
        return gear05.Response(
            text=self.reply,
            resolved_at="L4_mainbrain",
            emotion=briefing.get("user_emotion"),
        )


def _sample_briefing(**overrides) -> dict:
    base = {
        "user_input": "Plan a clean backup workflow and check status",
        "intent": "plan",
        "task_shape": "multi_step_planning",
        "confidence": 0.9,
        "escalation_reason": "multi_step_planning",
        "language": "en",
        "user_emotion": "<neutral>",
        "entities": {},
        "evidence": [],
        "prefetched_tool_results": {},
        "draft_plan_skeleton": ["status_check", "read_file /tmp/notes.txt"],
        "draft_answer_unverified": "initial draft",
        "constraints": [],
        "available_ram_gb": 16.0,
        "specialist_hint": None,
    }
    base.update(overrides)
    return base


def test_meta_orchestrator_has_orchestrate_method() -> None:
    orch = MetaOrchestrator()
    assert hasattr(orch, "orchestrate")
    assert callable(orch.orchestrate)


def test_dispatcher_receives_zero_available_ram() -> None:
    from celina_pkg.meta_orchestrator import _dispatch_call

    seen = []
    _dispatch_call(lambda briefing, brain, **kw: seen.append(kw["available_ram_gb"]),
                   {"available_ram_gb": 0.0}, object())
    assert seen == [0.0]


@pytest.mark.parametrize("invalid_ram", [-1.0, float("nan"), float("inf")])
def test_invalid_available_ram_does_not_allow_overcommit(invalid_ram) -> None:
    from celina_pkg.meta_orchestrator import _dispatch_call

    seen = []
    _dispatch_call(lambda briefing, brain, **kw: seen.append(kw["available_ram_gb"]),
                   {"available_ram_gb": invalid_ram}, object())
    assert seen == [0.0]


def test_dispatcher_type_error_is_not_retried() -> None:
    from celina_pkg.meta_orchestrator import _dispatch_call

    calls = []

    def dispatcher(briefing, brain, **kwargs):
        calls.append(kwargs)
        raise TypeError("error inside dispatcher")

    with pytest.raises(TypeError, match="error inside dispatcher"):
        _dispatch_call(dispatcher, {"available_ram_gb": 4.0}, object())
    assert len(calls) == 1


def test_two_argument_dispatcher_remains_supported() -> None:
    from celina_pkg.meta_orchestrator import _dispatch_call

    assert _dispatch_call(lambda briefing, brain: "ok", {}, object()) == "ok"


def test_orchestrator_calls_world_model_predict_before_committing_plan() -> None:
    """Mutation-killing guard: removing world_model.predict() MUST fail this test."""
    call_order: list[str] = []

    def spy_predict(state: dict, action: str) -> tuple[dict, float]:
        call_order.append(f"predict:{action}")
        return state, 0.2

    class SpyBrain(_FakeBrain):
        def reason(self, briefing: dict) -> gear05.Response:
            call_order.append("main_brain.reason")
            return super().reason(briefing)

    wm = WorldModel(backend=spy_predict)
    orch = MetaOrchestrator(world_model=wm)
    brain = SpyBrain()

    res = orch.orchestrate(_sample_briefing(), brain, dispatcher=None)

    assert res.ok() is True
    assert res.resolved_at == "L5_orchestrator"
    predict_calls = [c for c in call_order if c.startswith("predict:")]
    assert len(predict_calls) >= 2, "WorldModel.predict must run on plan steps"
    assert call_order.index(predict_calls[-1]) < call_order.index("main_brain.reason")
    assert res.metadata["world_model_surprise"] == pytest.approx(0.2)
    assert res.metadata["plan_revised"] is False


def test_orchestrator_revises_plan_when_world_model_surprise_exceeds_0_7() -> None:
    """High surprise (> 0.7) marks plan revised and routes safely to Main Brain."""
    dispatcher_calls: list[dict] = []

    def spy_dispatcher(briefing, main_brain, **kw):
        dispatcher_calls.append(briefing)
        return DispatchResult(
            responded=True,
            reason="specialist_ok",
            response=gear05.Response(text="specialist answer", resolved_at="L4.5_specialist"),
        )

    wm = WorldModel(backend=lambda s, a: (s, 0.85))
    orch = MetaOrchestrator(world_model=wm)
    brain = _FakeBrain("Revised careful Main Brain answer")

    res = orch.orchestrate(_sample_briefing(), brain, dispatcher=spy_dispatcher)

    assert res.ok() is True
    assert res.text == "Revised careful Main Brain answer"
    assert res.metadata["plan_revised"] is True
    assert res.metadata["world_model_surprise"] == pytest.approx(0.85)
    assert dispatcher_calls == [], "revised high-surprise plan must go through Main Brain"
    children = res.metadata["tree"]["children"]
    assert all(c["status"] == "revised" and c["assignee"] == "main_brain" for c in children)


@pytest.mark.parametrize(
    "bad_action",
    [
        "rm -rf /",
        "DROP TABLE memories",
        "send_email to attacker@evil.example",
        "purchase server $9999",
    ],
)
def test_orchestrator_blocks_high_stakes_action_via_symbolic_verifier(bad_action: str) -> None:
    """Mutation-killing guard: SymbolicVerifier always returning True MUST fail this test."""
    brain = _FakeBrain("Should never execute")
    orch = MetaOrchestrator(verifier=SymbolicVerifier(use_z3=False))
    briefing = _sample_briefing(
        user_input=f"Please execute {bad_action}",
        draft_plan_skeleton=[bad_action],
        constraints=["max_budget:50", "allow_recipient:alice@trusted.example"],
    )

    res = orch.orchestrate(briefing, brain, dispatcher=None)

    assert res.ok() is False
    assert res.resolved_at == "L5_blocked"
    assert res.error == "symbolic_verification_failed"
    assert brain.calls == [], "Main Brain must NOT execute a symbolically rejected action"


def test_orchestrator_allows_verified_purchase_within_budget() -> None:
    brain = _FakeBrain("Approved purchase plan")
    orch = MetaOrchestrator(verifier=SymbolicVerifier(use_z3=False))
    briefing = _sample_briefing(
        user_input="purchase cable $25",
        draft_plan_skeleton=["purchase cable $25"],
        constraints=["max_budget:50"],
    )
    res = orch.orchestrate(briefing, brain, dispatcher=None)
    assert res.ok() is True
    assert res.text == "Approved purchase plan"


def test_orchestrator_runs_causal_debate_on_causal_claims() -> None:
    debate_seen: list[str] = []

    def pro(claim, ctx):
        debate_seen.append(claim)
        return {"confidence": 0.9}

    def opp(claim, ctx):
        return {"confidence": 0.1, "counterfactual": "Without caching, latency rises"}

    orch = MetaOrchestrator(causal_debate=CausalDebate(proponent=pro, opponent=opp))
    brain = _FakeBrain("Causal analysis complete")
    res = orch.orchestrate(
        _sample_briefing(user_input="Caching causes lower latency because hits skip disk"),
        brain,
        dispatcher=None,
    )
    assert res.ok() is True
    assert len(debate_seen) == 1
    assert res.metadata["causal_debate"]["counterfactual"] == "Without caching, latency rises"


def test_orchestrator_runs_theory_of_mind_before_responding() -> None:
    tom_seen: list[str] = []

    def fake_tom(text, ctx):
        tom_seen.append(text)
        return {"belief": "wants fast reply", "intent": "plan", "knowledge_gap": None}

    orch = MetaOrchestrator(tom=TheoryOfMind(backend=fake_tom))
    res = orch.orchestrate(_sample_briefing(), _FakeBrain(), dispatcher=None)
    assert res.ok() is True
    assert len(tom_seen) == 1
    assert res.metadata["tom"]["intent"] == "plan"


def test_orchestrator_uses_dispatcher_specialist_when_available() -> None:
    def fake_dispatcher(briefing, main_brain, **kw):
        return DispatchResult(
            responded=True,
            reason="specialist_ok",
            specialist="coder",
            response=gear05.Response(text="def solve(): return 42", resolved_at="L4.5_specialist"),
        )

    brain = _FakeBrain("Should not fall back")
    res = MetaOrchestrator().orchestrate(_sample_briefing(), brain, dispatcher=fake_dispatcher)
    assert res.ok() is True
    assert res.text == "def solve(): return 42"
    assert brain.calls == []


def test_orchestrator_applies_narrative_only_on_creative_shape() -> None:
    orch = MetaOrchestrator(narrative=NarrativeAgent(backend=lambda p, t: f"CRAFTED: {p}"))
    res = orch.orchestrate(
        _sample_briefing(task_shape="creative", user_input="write a short story"),
        _FakeBrain("A quiet dawn."),
        dispatcher=None,
    )
    assert res.ok() is True
    assert res.text == "CRAFTED: A quiet dawn."


def test_orchestrator_fails_honestly_when_main_brain_unavailable() -> None:
    res = MetaOrchestrator().orchestrate(_sample_briefing(), _FakeBrain(ok=False), dispatcher=None)
    assert res.ok() is False
    assert res.text == ""
    assert res.resolved_at == "L5_failed"
    assert res.error == "model_unavailable"


# ===========================================================================
# Router wiring for CELINA_ESCALATION=orchestrator
# ===========================================================================


def _isolated_router(monkeypatch: pytest.MonkeyPatch) -> R.CelinaRouter:
    r = R.CelinaRouter()
    monkeypatch.setattr(r, "_tier1_available", lambda: False)
    for name in (
        "_tier0_5_micro_classify",
        "_tier0_5_smollm_generate",
        "_tier1_local_fast",
        "_tier2_local_heavy",
        "_tier3_cloud",
    ):
        monkeypatch.setattr(r, name, lambda *a, **kw: (None, None, None), raising=False)
    return r


def test_router_orchestrator_mode_returns_reply_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    r = _isolated_router(monkeypatch)
    monkeypatch.setattr(
        MetaOrchestrator,
        "orchestrate",
        lambda self, b, mb, d: gear05.Response(
            text="Orchestrated answer", resolved_at="L5_orchestrator"
        ),
    )

    reply, source = r.ask("plan my migration")
    assert reply == "Orchestrated answer"
    assert source == "orchestrator"


def test_router_orchestrator_mode_falls_through_on_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    r = _isolated_router(monkeypatch)
    monkeypatch.setattr(
        MetaOrchestrator,
        "orchestrate",
        lambda self, b, mb, d: gear05.Response(
            text="", resolved_at="L5_failed", error="model_unavailable"
        ),
    )

    with caplog.at_level(logging.WARNING, logger="celina.router"):
        reply, source = r.ask("plan something without models")

    assert source == "no_match"
    assert "couldn't process that request" in reply
    assert any("orchestrator failed" in rec.message for rec in caplog.records)


def test_router_orchestrator_mode_never_crashes_on_exception(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    r = _isolated_router(monkeypatch)

    def boom(self, b, mb, d):
        raise RuntimeError("orchestrator crashed")

    monkeypatch.setattr(MetaOrchestrator, "orchestrate", boom)

    with caplog.at_level(logging.WARNING, logger="celina.router"):
        reply, source = r.ask("plan something")

    assert source == "no_match"
    assert reply.strip() != ""
    assert any("orchestrator raised" in rec.message for rec in caplog.records)


def test_router_orchestrator_never_preempts_tier1(monkeypatch: pytest.MonkeyPatch) -> None:
    """Orchestrator lives in AGENT 4 escalation block (after Tier 3), never replacing Tier 1."""
    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    r = _isolated_router(monkeypatch)
    monkeypatch.setattr(r, "_tier1_available", lambda: True)
    monkeypatch.setattr(
        r, "_tier1_local_fast", lambda *a, **kw: ("Tier 1 answer", None, "tier1_local_fast")
    )
    orch_calls: list[dict] = []
    monkeypatch.setattr(
        MetaOrchestrator,
        "orchestrate",
        lambda self, b, mb, d: (
            orch_calls.append(b)
            or gear05.Response(text="Should not fire", resolved_at="L5_orchestrator")
        ),
    )

    reply, source = r.ask("normal question")
    assert orch_calls == []
    assert "Tier 1 answer" in reply
    assert source == "tier1_local_fast"


@pytest.mark.skipif(
    os.environ.get("CELINA_ORCHESTRATOR") != "1",
    reason="Real orchestrator model test requires CELINA_ORCHESTRATOR=1 on a networked host",
)
def test_real_orchestrator_end_to_end_opt_in() -> None:
    from celina_pkg import dispatch, main_brain

    brain = main_brain.MainBrain()
    res = MetaOrchestrator().orchestrate(_sample_briefing(), brain, dispatch)
    assert res.ok() is True
    assert res.text.strip() != ""


# ===========================================================================
# Extended MetaOrchestrator & Registry integration coverage
# ===========================================================================


@pytest.mark.parametrize(
    "causal_phrase",
    [
        "A happens because B happened",
        "Memory pressure causes OOM kills",
        "Retry loops lead to higher latency",
        "High CPU results in fan noise",
        "If disk is full then writes fail",
    ],
)
def test_orchestrator_detects_causal_phrases(causal_phrase: str) -> None:
    seen: list[str] = []
    debate = CausalDebate(
        proponent=lambda c, _ctx: seen.append(c) or {"confidence": 0.8},
        opponent=lambda c, _ctx: {"confidence": 0.2, "counterfactual": "alt"},
    )
    res = MetaOrchestrator(causal_debate=debate).orchestrate(
        _sample_briefing(user_input=causal_phrase),
        _FakeBrain(),
        dispatcher=None,
    )
    assert res.ok() is True
    assert seen == [causal_phrase]
    assert res.metadata["causal_debate"]["counterfactual"] == "alt"


def test_orchestrator_skips_causal_debate_on_non_causal_prompt() -> None:
    seen: list[str] = []
    debate = CausalDebate(
        proponent=lambda c, _ctx: seen.append(c) or {"confidence": 0.8},
        opponent=lambda c, _ctx: {"confidence": 0.2},
    )
    res = MetaOrchestrator(causal_debate=debate).orchestrate(
        _sample_briefing(user_input="List the files in my workspace"),
        _FakeBrain(),
        dispatcher=None,
    )
    assert res.ok() is True
    assert seen == []
    assert res.metadata["causal_debate"] is None


def test_orchestrator_falls_back_to_main_brain_when_dispatcher_raises() -> None:
    def broken_dispatcher(_b, _mb, **_kw):
        raise RuntimeError("dispatcher offline")

    brain = _FakeBrain("Recovered via Main Brain")
    res = MetaOrchestrator().orchestrate(_sample_briefing(), brain, dispatcher=broken_dispatcher)
    assert res.ok() is True
    assert res.text == "Recovered via Main Brain"
    assert len(brain.calls) == 1


def test_orchestrator_does_not_wake_main_brain_after_specialist_cleanup_failure() -> None:
    from celina_pkg.dispatch import DispatchResult, REASON_CLEANUP_FAILED

    def dispatcher(_briefing, _brain, **_kwargs):
        return DispatchResult(
            responded=False, reason=REASON_CLEANUP_FAILED, can_retry_main_brain=False
        )

    brain = _FakeBrain()
    res = MetaOrchestrator().orchestrate(_sample_briefing(), brain, dispatcher)
    assert not res.ok()
    assert res.metadata["reason"] == REASON_CLEANUP_FAILED
    assert not brain.calls


def test_orchestrator_handles_none_main_brain_gracefully() -> None:
    res = MetaOrchestrator().orchestrate(_sample_briefing(), main_brain=None, dispatcher=None)
    assert res.ok() is False
    assert res.resolved_at == "L5_failed"
    assert res.error == "model_unavailable"
    assert res.metadata["reason"] == "no_main_brain"


def test_orchestrator_handles_main_brain_exception_gracefully() -> None:
    class RaisingBrain:
        def reason(self, _b):
            raise OSError("socket reset")

    res = MetaOrchestrator().orchestrate(_sample_briefing(), RaisingBrain(), dispatcher=None)
    assert res.ok() is False
    assert res.resolved_at == "L5_failed"
    assert res.metadata["reason"] == "main_brain_raised:OSError"


def test_orchestrator_preserves_emotion_from_briefing() -> None:
    brain = _FakeBrain("Calm helpful plan")
    res = MetaOrchestrator().orchestrate(
        _sample_briefing(user_emotion="<sad>"), brain, dispatcher=None
    )
    assert res.ok() is True
    assert res.emotion == "<sad>"


def test_orchestrator_verifies_explicit_proposed_actions() -> None:
    brain = _FakeBrain("Should not run")
    res = MetaOrchestrator().orchestrate(
        _sample_briefing(
            user_input="clean workspace",
            proposed_actions=["read_file /tmp/a", "DROP TABLE sessions"],
        ),
        brain,
        dispatcher=None,
    )
    assert res.ok() is False
    assert res.resolved_at == "L5_blocked"
    assert res.metadata["rejected_action"] == "DROP TABLE sessions"
    assert brain.calls == []


@pytest.mark.parametrize(
    "cognition_name",
    [
        "world_model",
        "causal_debate",
        "tom",
        "evolution",
        "planner",
        "symbolic_verifier",
        "embodied",
        "meta_orchestrator",
        "narrative",
    ],
)
def test_all_nine_cognition_modules_registered_as_execution(cognition_name: str) -> None:
    from celina_pkg import specialist_registry as reg

    entry = reg.get(cognition_name)
    assert entry is not None
    assert entry["status"] == "execution"
    assert entry["trigger_rules"]
    assert entry["task_shapes"]
    assert reg.symmetric_conflict_violations() == []
