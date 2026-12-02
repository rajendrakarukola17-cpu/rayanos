"""Agent 4: the CELINA_ESCALATION wiring inside `CelinaRouter.ask()`.

The two tests below are the ones requested, adapted to what `ask()` actually
is: it returns `tuple[str, str]`, not a `Response`, and it never holds a failed
Gear 0.5 `Response` to branch on -- in the live path Gear 0.5 returns strings.
So "assert L3_failed response returned" is asserted as the observable user
outcome instead: the honest `no_match` text, unchanged, with escalation never
consulted.

Escalation is a *last* resort. Every test here pins that it cannot preempt a
tier that would have answered.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import router as R  # noqa: E402
from celina_pkg.gear05 import Response  # noqa: E402


@pytest.fixture
def stated(monkeypatch):
    """A router whose every tier declines, so `ask()` reaches the dead end."""
    r = R.CelinaRouter()

    # Force Tier 0 reflex to miss and pin the tier walk to the exhausted path.
    monkeypatch.setattr(r, "_tier1_available", lambda: False)
    for name in ("_tier0_5_micro_classify", "_tier0_5_smollm_generate",
                 "_tier1_local_fast", "_tier2_local_heavy", "_tier3_cloud"):
        monkeypatch.setattr(
            r, name, lambda *a, **kw: (None, "declined for test", None), raising=False
        )
    monkeypatch.setattr(r, "_tier1_available", lambda: False)
    return r


def _escalation_calls(monkeypatch) -> list[tuple]:
    """Replace module-level `escalate` with a recorder returning a known answer."""
    calls: list[tuple] = []

    def fake(user_input, route_result=None, gear05_response=None, **kw):
        calls.append((user_input, route_result, gear05_response, kw))
        return Response(text="main brain answer", resolved_at="L4_mainbrain")

    monkeypatch.setattr(R, "escalate", fake)
    return calls


# -- the requested test 1 ----------------------------------------------------


def test_escalation_disabled_by_default(monkeypatch, stated):
    """No CELINA_ESCALATION => escalate() is never called, behaviour unchanged."""
    monkeypatch.delenv("CELINA_ESCALATION", raising=False)
    calls = _escalation_calls(monkeypatch)

    reply, source = stated.ask("do something that no tier can serve")

    assert calls == [], "escalate() must not be consulted when disabled"
    assert source == "no_match", f"expected the honest dead end, got {source!r}"
    assert "couldn't process that request" in reply


def test_escalation_default_is_not_an_empty_response(monkeypatch, stated):
    """The regression guard: the dead end must stay informative, not empty.

    Returning an empty L3_failed here would replace the guidance users get
    today with silence, on every machine that has no GGUF.
    """
    monkeypatch.delenv("CELINA_ESCALATION", raising=False)
    _escalation_calls(monkeypatch)

    reply, source = stated.ask("anything")

    assert reply.strip() != "", "must never return an empty reply"
    assert source == "no_match"


@pytest.mark.parametrize("mode", ["none", "", "NONE", "Main_Brain"])
def test_non_enabling_values_do_not_escalate(monkeypatch, stated, mode):
    """Only the exact value 'main_brain' enables it."""
    monkeypatch.setenv("CELINA_ESCALATION", mode)
    calls = _escalation_calls(monkeypatch)

    reply, source = stated.ask("anything")

    assert calls == [], f"{mode!r} must not enable escalation"
    assert source == "no_match"


# -- the requested test 2 ----------------------------------------------------


def test_escalation_enabled_calls_escalate(monkeypatch, stated):
    """CELINA_ESCALATION=main_brain => escalate() is called and its text is used."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    calls = _escalation_calls(monkeypatch)

    reply, source = stated.ask("do something that no tier can serve")

    assert len(calls) == 1, "escalate() should be consulted exactly once"
    assert source == "main_brain_escalation"
    assert reply == "main brain answer"


def test_escalate_is_called_with_its_real_signature(monkeypatch, stated):
    """Guards the sketch's `main_brain=` kwarg, which does not exist."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    calls = _escalation_calls(monkeypatch)

    stated.ask("anything")

    user_input, route_result, gear05_response, kwargs = calls[0]
    assert user_input == "anything"
    assert "main_brain" not in kwargs
    assert isinstance(gear05_response, Response)
    assert gear05_response.resolved_at == "L3_failed"
    assert gear05_response.error == "model_unavailable"


def test_escalation_reports_no_multi_turn_context(monkeypatch, stated):
    """ask() has no view of conversation state; claiming it would be a guess."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    calls = _escalation_calls(monkeypatch)

    stated.ask("anything")

    assert calls[0][3]["multi_turn"] is False


# -- escalation must never mask a working tier ------------------------------


def test_escalation_does_not_run_when_a_tier_answers(monkeypatch):
    """The whole point of appending it last: it can never preempt Tier 1/2/3."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    calls = _escalation_calls(monkeypatch)

    r = R.CelinaRouter()
    monkeypatch.setattr(r, "_tier1_available", lambda: True)
    monkeypatch.setattr(
        r, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None), raising=False
    )
    monkeypatch.setattr(
        r, "_tier0_5_smollm_generate", lambda *a, **kw: (None, None, None), raising=False
    )
    monkeypatch.setattr(
        r, "_tier1_local_fast", lambda *a, **kw: ("a real answer", None, "tier1"), raising=False
    )

    reply, source = r.ask("something the fast tier can serve")

    assert calls == [], "escalation must not run when a tier answered"
    assert "a real answer" in reply


def test_failed_escalation_falls_through_to_the_honest_dead_end(monkeypatch, stated):
    """A failed escalation must not consume the turn or empty the reply."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")

    def failing(*a, **kw):
        return Response(
            text="", resolved_at="L4_failed", error="model_unavailable",
            metadata={"reason": "model_file_absent"},
        )

    monkeypatch.setattr(R, "escalate", failing)

    reply, source = stated.ask("anything")

    assert source == "no_match", "a failed escalation must fall through"
    assert "couldn't process that request" in reply


def test_escalation_raising_does_not_break_the_reply(monkeypatch, stated):
    """Contract: a broken escalation degrades to the dead end, never crashes."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")

    def boom(*a, **kw):
        raise RuntimeError("escalation exploded")

    monkeypatch.setattr(R, "escalate", boom)

    reply, source = stated.ask("anything")
    assert source == "no_match"
    assert reply.strip() != ""


# -- the reserved orchestrator path -----------------------------------------


def test_orchestrator_mode_does_not_escalate(monkeypatch, stated):
    """Reserved for Agent 5: it must not silently behave like main_brain."""
    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    calls = _escalation_calls(monkeypatch)

    reply, source = stated.ask("anything")

    assert calls == [], "orchestrator is not implemented and must not escalate"
    assert source == "no_match"
    assert "couldn't process that request" in reply


# -- the wiring is where it claims to be ------------------------------------


def test_escalation_is_appended_after_the_tier3_attempt():
    """Source-level guard: appended last, never in front of a tier."""
    src = (REPO_ROOT / "features" / "celina" / "celina_pkg" / "router.py").read_text()
    tier3 = src.index("_tier3_cloud(")
    call = src.index("self._agent4_maybe_escalate(")
    dead_end = src.index("All tiers exhausted")
    assert tier3 < call < dead_end


def test_escalation_helper_is_a_method_on_the_router():
    assert hasattr(R.CelinaRouter, "_agent4_maybe_escalate")
