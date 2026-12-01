"""Gate 47: controlled action helpers cannot bypass trusted broker dispatch."""

import pytest

pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import controlled_computer_use as controlled


def test_unbacked_direct_act_never_calls_executor_or_ledger(monkeypatch):
    """Raw staged actions cannot reach an executor or initialize the ledger."""
    calls = []
    monkeypatch.setattr(controlled.evidence, "get_evidence_ledger", lambda: calls.append("ledger"))
    staged = controlled.ControlledAction(action="click", target="fixture")
    observation = controlled.ControlledObservation(active_app="Fixture")
    executed, result, evidence_id = controlled.act_and_log(
        staged=staged, observation=observation,
        executor=lambda *_: calls.append("executor"),
    )
    assert not executed
    assert "denied" in result.lower()
    assert not evidence_id
    assert calls == []


def test_unbacked_controlled_mission_denied_before_observation(monkeypatch):
    """Even a true callback cannot begin observation or invoke an executor."""
    calls = []
    monkeypatch.setattr(controlled, "observe_desktop", lambda **kw: calls.append("observation"))
    plan = controlled.controlled_execute(
        goal="fixture", scope=controlled.ControlledScope(allowed_apps=["Fixture"]),
        inputs={}, staged_action=controlled.ControlledAction(action="click", target="fixture"),
        executor=lambda *_: calls.append("executor"), approval_cb=lambda *_: True,
    )
    assert plan.halt
    assert "denied" in plan.drift_reason.lower()
    assert not plan.approved
    assert not plan.executed
    assert calls == []
