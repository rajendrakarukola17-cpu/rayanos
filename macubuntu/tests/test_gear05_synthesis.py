"""Task A tests: synthesizing Response from the live Gear 0.5 path."""

from __future__ import annotations

import pytest

from celina_pkg import briefing, gear05
from celina_pkg import router as R


def _make_isolated_router(monkeypatch: pytest.MonkeyPatch) -> R.CelinaRouter:
    """Create a CelinaRouter whose Tier 1/2/3 all decline cleanly."""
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


def test_live_path_stores_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """Successful Tier 0.5 generation stores a Response with non-empty text."""
    r = _make_isolated_router(monkeypatch)
    assert r._last_gear05_response is None

    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: ("Quick local draft answer", None, "tier0_5_smolLM"),
    )

    reply, source = r.ask("summarize this quickly")

    assert "Quick local draft answer" in reply
    assert source == "tier0_5_smolLM"
    stored = r._last_gear05_response
    assert isinstance(stored, gear05.Response)
    assert stored.text == "Quick local draft answer"
    assert stored.resolved_at == "L3_gear05"
    assert stored.ok() is True


def test_live_micro_classify_also_stores_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """Successful Tier 0.5 micro-classify path also stores a Response."""
    r = _make_isolated_router(monkeypatch)
    monkeypatch.setattr(
        r,
        "_tier0_5_micro_classify",
        lambda *a, **kw: ("Timer set for 5 minutes.", None, "tier0_5_micro"),
    )

    reply, source = r.ask("set a 5 minute timer")
    assert "Timer set" in reply
    assert source == "tier0_5_micro"
    assert isinstance(r._last_gear05_response, gear05.Response)
    assert r._last_gear05_response.text == "Timer set for 5 minutes."
    assert r._last_gear05_response.resolved_at == "L3_gear05"


def test_failed_tier05_preserves_prior(monkeypatch: pytest.MonkeyPatch) -> None:
    """When Tier 0.5 fails after a prior success, _last_gear05_response is preserved."""
    r = _make_isolated_router(monkeypatch)
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: ("First good draft", None, "tier0_5_smolLM"),
    )
    r.ask("first turn succeeds")
    prior = r._last_gear05_response
    assert prior is not None
    assert prior.text == "First good draft"

    # Now Tier 0.5 fails transiently
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: (None, "timeout", None),
    )
    reply, source = r.ask("second turn fails")
    assert source == "no_match"
    assert r._last_gear05_response is prior
    assert r._last_gear05_response.text == "First good draft"


def test_escalation_uses_stored_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """Escalation receives _last_gear05_response and populates draft_answer_unverified."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    r = _make_isolated_router(monkeypatch)

    # Turn 1: Tier 0.5 succeeds and stores a draft Response
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: ("Stored Gear 0.5 draft", None, "tier0_5_smolLM"),
    )
    r.ask("turn one")
    assert r._last_gear05_response is not None

    # Turn 2: Tier 0.5 declines, escalation fires and builds a real briefing
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: (None, None, None),
    )
    captured: list[dict] = []

    def spy_escalate(user_input, route_result=None, gear05_response=None, **kw):
        built = briefing.build(user_input, route_result or {}, gear05_response, {}, 16.0)
        captured.append(built)
        return gear05.Response(text="Main Brain refined answer", resolved_at="L4_mainbrain")

    monkeypatch.setattr(R, "escalate", spy_escalate)

    reply, source = r.ask("turn two needs escalation")

    assert reply == "Main Brain refined answer"
    assert source == "main_brain_escalation"
    assert len(captured) == 1
    assert captured[0]["draft_answer_unverified"] == "Stored Gear 0.5 draft"


def test_emotion_propagates_from_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    """Response.emotion synthesized from sensed context reaches briefing['user_emotion']."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain")
    r = _make_isolated_router(monkeypatch)

    # Inject a sensed emotion token in Gear 0 route_result during Turn 1
    monkeypatch.setattr(
        R,
        "_agent2_gear0_decide",
        lambda _q: {"task_shape": "short_gen", "confidence": 0.9, "emotion": "<|HAPPY|>"},
    )
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: ("Glad to help!", None, "tier0_5_smolLM"),
    )
    r.ask("turn one happy")

    assert r._last_gear05_response is not None
    assert r._last_gear05_response.emotion == "<happy>"

    # Turn 2: escalate and assert briefing['user_emotion'] carries '<happy>'
    monkeypatch.setattr(
        r,
        "_tier0_5_smollm_generate",
        lambda *a, **kw: (None, None, None),
    )
    captured: list[dict] = []

    def spy_escalate(user_input, route_result=None, gear05_response=None, **kw):
        built = briefing.build(user_input, route_result or {}, gear05_response, {}, 16.0)
        captured.append(built)
        return gear05.Response(text="Escalated with emotion", resolved_at="L4_mainbrain")

    monkeypatch.setattr(R, "escalate", spy_escalate)
    r.ask("turn two escalate")

    assert len(captured) == 1
    assert captured[0]["user_emotion"] == "<happy>"
