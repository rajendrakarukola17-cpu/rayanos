"""End-to-end prototype coordinator; fake UI/actuators, not an OS boundary."""
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker, ApprovalProtocolError
from celina_pkg.approval_coordinator import ApprovalCoordinator
from celina_pkg.approval_transport import BrokerUIChannel, UIApprovalChannel


def setup(calls, *, target=lambda _: "test-target", execute=None):
    action = ActionSpec(validate=lambda args: args, target=target, may_display=lambda _: True,
                        execute=execute or (lambda args: calls.append(args)), risk="test", scope="fixture")
    broker = ApprovalBroker({"fixture_action": action}, ttl=10)
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="trusted-fixture")
    return broker, channel, responder, coordinator


def close(channel, responder):
    responder.close()
    channel.close()


def test_approved_action_runs_through_broker_and_none_return_is_not_a_denial():
    calls = []
    broker, channel, responder, coordinator = setup(calls)
    args = {"text": "full request", "nested": [1, 2]}
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", args)
            req = responder.receive()
            assert req.card.canonical_bytes.decode("ascii") in req.display_text
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            outcome = future.result(timeout=3)
        assert outcome.dispatched is True and outcome.value is None
        assert calls == [args]
        assert len(broker._grants) == 0
    finally:
        close(channel, responder)


def test_deny_or_ui_close_never_dispatches():
    for closing in (False, True):
        calls = []
        broker, channel, responder, coordinator = setup(calls)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(coordinator.review_and_execute, "fixture_action", {"value": 1})
                req = responder.receive()
                if closing:
                    responder.close()
                else:
                    assert responder.respond(req.card.request_id, req.card.payload_hash, False)
                outcome = future.result(timeout=3)
            assert not outcome.dispatched
            assert calls == [] and not broker._grants
        finally:
            close(channel, responder)


def test_target_change_after_review_denies_even_if_approved():
    calls = []
    current = ["one"]
    broker, channel, responder, coordinator = setup(calls, target=lambda _: current[0])
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", {})
            req = responder.receive()
            current[0] = "two"
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            outcome = future.result(timeout=3)
        assert not outcome.dispatched and not calls and not broker._grants
    finally:
        close(channel, responder)


def test_unknown_action_fails_without_prompting():
    calls = []
    _, channel, responder, coordinator = setup(calls)
    try:
        with pytest.raises(ApprovalProtocolError):
            coordinator.review_and_execute("unknown", {})
        assert calls == []
    finally:
        close(channel, responder)


def test_executor_exception_propagates_and_grant_remains_consumed():
    calls = []
    def raise_after_entry(args):
        calls.append(args)
        raise RuntimeError("action failed after entry")
    broker, channel, responder, coordinator = setup(calls, execute=raise_after_entry)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", {"n": 1})
            req = responder.receive()
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            with pytest.raises(RuntimeError, match="after entry"):
                future.result(timeout=3)
        assert calls == [{"n": 1}] and not broker._grants
    finally:
        close(channel, responder)


def test_request_mutation_during_review_does_not_change_executed_args():
    calls = []
    _, channel, responder, coordinator = setup(calls)
    args = {"nested": ["original"]}
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", args)
            req = responder.receive()
            args["nested"].append("late mutation")
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            outcome = future.result(timeout=3)
        assert outcome.dispatched and calls == [{"nested": ["original"]}]
    finally:
        close(channel, responder)


def test_overlapping_requests_fail_closed_without_resolving_active_review():
    calls = []
    broker, channel, responder, coordinator = setup(calls)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(coordinator.review_and_execute, "fixture_action", {"value": "first"})
            request = responder.receive()
            second = pool.submit(coordinator.review_and_execute, "fixture_action", {"value": "second"})
            assert not second.result(timeout=2).dispatched
            assert responder.respond(request.card.request_id, request.card.payload_hash, True)
            assert first.result(timeout=3).dispatched
        assert calls == [{"value": "first"}]
        assert not broker._pending and not broker._grants
    finally:
        close(channel, responder)


def test_expired_broker_request_never_dispatches():
    clock = [10.0]
    calls = []
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                      execute=lambda a: calls.append(a), risk="test", scope="fixture")
    broker = ApprovalBroker({"fixture_action": spec}, ttl=2, clock=lambda: clock[0])
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel, responder = BrokerUIChannel(host), UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", {})
            req = responder.receive()
            clock[0] = 12.0
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            assert not future.result(timeout=3).dispatched
        assert not calls and not broker._pending and not broker._grants
    finally:
        close(channel, responder)


def test_direct_checked_dispatch_reports_denial_and_spends_grant_once():
    calls = []
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                      execute=lambda a: calls.append(a), risk="test", scope="fixture")
    broker = ApprovalBroker({"fixture_action": spec})
    card = broker.create_request("fixture_action", {}, principal="fixture")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True)
    assert broker.execute_checked(grant, card.canonical_bytes, principal="fixture").dispatched
    assert not broker.execute_checked(grant, card.canonical_bytes, principal="fixture").dispatched
    assert calls == [{}]


def test_display_policy_changed_after_review_prevents_dispatch():
    calls = []
    display_allowed = [True]
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture",
                      may_display=lambda _: display_allowed[0],
                      execute=lambda x: calls.append(x), risk="test", scope="fixture")
    broker = ApprovalBroker({"fixture_action": spec})
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    channel, responder = BrokerUIChannel(host), UIApprovalChannel(ui)
    coordinator = ApprovalCoordinator(broker, channel, principal="fixture")
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(coordinator.review_and_execute, "fixture_action", {})
            req = responder.receive()
            display_allowed[0] = False
            assert responder.respond(req.card.request_id, req.card.payload_hash, True)
            assert not future.result(timeout=3).dispatched
        assert not calls and not broker._grants
    finally:
        close(channel, responder)


def test_unavailable_channel_is_not_a_fake_approval():
    calls = []
    broker, channel, responder, coordinator = setup(calls)
    try:
        channel.close()
        assert not coordinator.review_and_execute("fixture_action", {}).dispatched
        assert not calls and not broker._pending and not broker._grants
    finally:
        close(channel, responder)
