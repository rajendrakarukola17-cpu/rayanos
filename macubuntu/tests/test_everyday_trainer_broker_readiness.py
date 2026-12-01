"""Trainer readiness must not claim guarded actuators are available."""
from celina_pkg import everyday_trainer as trainer, tools


def test_broker_unavailable_report_keeps_pure_fast_intents(monkeypatch):
    monkeypatch.setattr(tools, "_trusted_fast_intent_dispatch_available", lambda: False)
    report = trainer.run_multi_agent_training(save_report=False)
    guarded = [case for case in trainer.TRAINING_CURRICULUM if case.kind == "actuating_fast_intent"]
    assert len(guarded) == 18
    assert report["unavailable"] == len(guarded)
    assert report["failed"] == len(guarded)
    assert report["passed"] == report["total_cases"] - len(guarded)
    assert report["readiness_pct"] == 77.5
    assert {f["prompt"] for f in report["failures"]} == {c.prompt for c in guarded}
    assert all(f["reason"] == "broker_unavailable" for f in report["failures"])
    assert "Unavailable without trusted broker: 18" in trainer.format_training_report(report)
    for case in trainer.TRAINING_CURRICULUM:
        if case.kind == "fast_intent":
            assert trainer._evaluate_case(case)[0]


def test_guarded_case_does_not_call_dispatcher(monkeypatch):
    monkeypatch.setattr(tools, "_trusted_fast_intent_dispatch_available", lambda: False)
    def unexpected(*args, **kwargs):
        raise AssertionError("guarded dispatcher was called")
    monkeypatch.setattr(tools, "handle_fast_intent", unexpected)
    case = next(c for c in trainer.TRAINING_CURRICULUM if c.kind == "actuating_fast_intent")
    ok, message, reason = trainer._evaluate_case(case)
    assert not ok and reason == "broker_unavailable" and "Unavailable" in message
