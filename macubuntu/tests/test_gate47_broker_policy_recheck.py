"""Broker prototype policy rechecks using injected actions; not OS isolation."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker


def issue(policy, *, clock=None):
    calls = []
    action = ActionSpec(validate=lambda a: a, target=lambda _: "fixture-target",
                        may_display=policy, execute=lambda a: calls.append(a) or "done",
                        risk="fixture", scope="test")
    kwargs = {"clock": clock, "ttl": 2} if clock else {}
    broker = ApprovalBroker({"fixture": action}, **kwargs)
    card = broker.create_request("fixture", {"message": "original"}, principal="test-peer")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True)
    assert grant is not None
    return broker, card, grant, calls


@pytest.mark.parametrize("after", [False, None, 1, "yes", "raise"])
def test_changed_or_invalid_policy_burns_grant_and_never_executes(after):
    current = [True]
    def policy(_args):
        if current[0] == "raise":
            raise RuntimeError("policy unavailable")
        return current[0]
    broker, card, grant, calls = issue(policy)
    current[0] = after
    assert broker.execute(grant, card.canonical_bytes, principal="test-peer") is None
    current[0] = True
    assert broker.execute(grant, card.canonical_bytes, principal="test-peer") is None
    assert calls == []


def test_policy_recheck_uses_isolated_copy_of_approved_arguments():
    observed = []
    def policy(args):
        observed.append(args["message"])
        args["message"] = "policy-local mutation"
        return True
    broker, card, grant, calls = issue(policy)
    assert broker.execute(grant, card.canonical_bytes, principal="test-peer") == "done"
    assert observed == ["original", "original"]
    assert calls == [{"message": "original"}]


def test_expiry_during_policy_recheck_does_not_dispatch():
    clock = [10.0]
    calls_to_policy = []
    def policy(_args):
        calls_to_policy.append(True)
        if len(calls_to_policy) == 2:
            clock[0] = 12.0
        return True
    broker, card, grant, calls = issue(policy, clock=lambda: clock[0])
    assert broker.execute(grant, card.canonical_bytes, principal="test-peer") is None
    assert len(calls_to_policy) == 2
    assert calls == []
