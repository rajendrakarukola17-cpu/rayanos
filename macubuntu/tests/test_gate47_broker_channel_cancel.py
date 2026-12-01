"""Cancellation tests for prototype channel; socket pairs are not peer authentication."""
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker
from celina_pkg import approval_transport
from celina_pkg.approval_transport import BrokerUIChannel, card_from_message, read_message, send_message


def make_request():
    calls = []
    action = ActionSpec(validate=lambda a: a, target=lambda _: "fixture",
                        may_display=lambda _: True, execute=lambda a: calls.append(a),
                        risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"value": "x"}, principal="fixture")
    return broker, card, calls


def test_cancel_inflight_channel_burns_pending_and_interrupts_read():
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    try:
        host.settimeout(1)
        ui.settimeout(1)
        channel = BrokerUIChannel(host)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            channel.close()
            channel.close()
            assert future.result(timeout=2) is None
        assert broker.accept_ui_response(card.request_id, card.payload_hash, True) is None
        assert calls == []
    finally:
        host.close()
        ui.close()


def test_closed_channel_never_sends_and_burns_new_request():
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    try:
        host.settimeout(1)
        ui.settimeout(1)
        channel = BrokerUIChannel(host)
        channel.close()
        assert channel.request(broker, card) is None
        assert ui.recv(1) == b""
        assert broker.accept_ui_response(card.request_id, card.payload_hash, True) is None
        assert calls == []
    finally:
        host.close()
        ui.close()


def test_close_after_response_received_but_before_acceptance_denies(monkeypatch):
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    received = threading.Event()
    resume = threading.Event()
    original_read = approval_transport.read_message
    def blocked_read(sock):
        value = original_read(sock)
        received.set()
        if not resume.wait(timeout=2):
            raise RuntimeError("test synchronization timeout")
        return value
    try:
        host.settimeout(1)
        ui.settimeout(1)
        monkeypatch.setattr(approval_transport, "read_message", blocked_read)
        channel = BrokerUIChannel(host)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            assert received.wait(timeout=2)
            channel.close()
            resume.set()
            assert future.result(timeout=2) is None
        assert broker.accept_ui_response(card.request_id, card.payload_hash, True) is None
        assert not calls
    finally:
        resume.set()
        host.close()
        ui.close()


def test_close_after_grant_issuance_revokes_unspent_grant():
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    try:
        host.settimeout(1)
        ui.settimeout(1)
        channel = BrokerUIChannel(host)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            assert grant is not None
            channel.close()
            broker.execute(grant, card.canonical_bytes, principal="fixture")
            assert calls == []
    finally:
        host.close()
        ui.close()


def test_close_revokes_all_unspent_grants_only_for_that_channel():
    broker, first, calls = make_request()
    second = broker.create_request("test", {"value": "second"}, principal="fixture")
    third = broker.create_request("test", {"value": "third"}, principal="fixture")
    host_a, ui_a = socket.socketpair()
    host_b, ui_b = socket.socketpair()
    for sock in (host_a, ui_a, host_b, ui_b):
        sock.settimeout(1)
    channel_a, channel_b = BrokerUIChannel(host_a), BrokerUIChannel(host_b)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            def obtain(channel, ui, card):
                future = pool.submit(channel.request, broker, card)
                assert card_from_message(read_message(ui)) == card
                send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
                grant = future.result(timeout=2)
                assert grant is not None
                return grant
            grant_a1 = obtain(channel_a, ui_a, first)
            grant_a2 = obtain(channel_a, ui_a, second)
            grant_b = obtain(channel_b, ui_b, third)
            channel_a.close()
            broker.execute(grant_a1, first.canonical_bytes, principal="fixture")
            broker.execute(grant_a2, second.canonical_bytes, principal="fixture")
            assert calls == []
            broker.execute(grant_b, third.canonical_bytes, principal="fixture")
            assert calls == [{"value": "third"}]
    finally:
        channel_a.close()
        channel_b.close()
        ui_a.close()
        ui_b.close()


def test_one_channel_rejects_request_from_a_different_broker():
    broker, first, calls = make_request()
    other_broker, other_card, other_calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, first)
            assert card_from_message(read_message(ui)) == first
            send_message(ui, {"request_id": first.request_id, "payload_hash": first.payload_hash, "decision": False})
            assert future.result(timeout=2) is None
        assert channel.request(other_broker, other_card) is None
        ui.settimeout(0.05)
        with pytest.raises(socket.timeout):
            ui.recv(1)
        assert other_broker.accept_ui_response(other_card.request_id, other_card.payload_hash, True) is None
        assert not calls and not other_calls
    finally:
        channel.close()
        ui.close()


def test_peer_disconnect_before_dispatch_denies_grant():
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            ui.close()
            broker.execute(grant, card.canonical_bytes, principal="fixture")
            assert calls == []
    finally:
        channel.close()
        ui.close()


def test_close_during_policy_recheck_prevents_dispatch():
    recheck_started = threading.Event()
    resume = threading.Event()
    calls = []
    policy_checks = []
    def policy(_args):
        policy_checks.append(True)
        if len(policy_checks) == 2:
            recheck_started.set()
            if not resume.wait(2):
                raise RuntimeError("test synchronization timeout")
        return True
    action = ActionSpec(validate=lambda a: a, target=lambda _: "fixture",
                        may_display=policy, execute=lambda a: calls.append(a), risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"value": "x"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            future = pool.submit(broker.execute, grant, card.canonical_bytes, principal="fixture")
            assert recheck_started.wait(2)
            channel.close()
            resume.set()
            future.result(timeout=2)
        assert calls == []
    finally:
        resume.set()
        channel.close()
        ui.close()


def test_closed_session_cannot_issue_another_grant():
    broker, first, calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, first)
            assert card_from_message(read_message(ui)) == first
            send_message(ui, {"request_id": first.request_id, "payload_hash": first.payload_hash, "decision": False})
            assert future.result(timeout=2) is None
        session = channel._session
        channel.close()
        other = broker.create_request("test", {"value": "other"}, principal="fixture")
        assert broker.accept_ui_response(other.request_id, other.payload_hash, True, session=session) is None
        assert broker.accept_ui_response(other.request_id, other.payload_hash, True) is None
        assert not calls
    finally:
        channel.close()
        ui.close()


def test_close_cannot_undo_action_already_entered():
    # Documents a real lifecycle limit: shutdown cannot reverse a started action.
    entered = threading.Event()
    resume = threading.Event()
    calls = []
    def execute(args):
        entered.set()
        if not resume.wait(2):
            raise RuntimeError("test synchronization timeout")
        calls.append(args)
    action = ActionSpec(validate=lambda a: a, target=lambda _: "fixture",
                        may_display=lambda _: True, execute=execute, risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"value": "x"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            future = pool.submit(broker.execute, grant, card.canonical_bytes, principal="fixture")
            assert entered.wait(2)
            channel.close()
            resume.set()
            future.result(timeout=2)
        assert calls == [{"value": "x"}]
    finally:
        resume.set()
        channel.close()
        ui.close()


def test_close_during_target_recheck_prevents_dispatch():
    recheck_started = threading.Event()
    resume = threading.Event()
    calls = []
    target_checks = []
    def target(_args):
        target_checks.append(True)
        if len(target_checks) == 2:
            recheck_started.set()
            if not resume.wait(2):
                raise RuntimeError("test synchronization timeout")
        return "fixture"
    action = ActionSpec(validate=lambda a: a, target=target, may_display=lambda _: True,
                        execute=lambda a: calls.append(a), risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"value": "x"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            future = pool.submit(broker.execute, grant, card.canonical_bytes, principal="fixture")
            assert recheck_started.wait(2)
            channel.close()
            resume.set()
            future.result(timeout=2)
        assert not calls
    finally:
        resume.set()
        channel.close()
        ui.close()


def test_session_rejected_by_unrelated_broker_and_invalid_session_denied():
    broker, card, calls = make_request()
    other, other_card, other_calls = make_request()
    session = broker._new_session(lambda: True)
    assert other.accept_ui_response(other_card.request_id, other_card.payload_hash, True, session=session) is None
    assert broker.accept_ui_response(card.request_id, card.payload_hash, True, session=object()) is None
    with pytest.raises(ValueError):
        other.revoke_session(session)
    assert not calls and not other_calls


def test_peer_write_shutdown_before_dispatch_denies_grant():
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            assert grant is not None
            ui.shutdown(socket.SHUT_WR)
            broker.execute(grant, card.canonical_bytes, principal="fixture")
        assert not calls
    finally:
        channel.close()
        ui.close()


def test_peer_disconnect_after_response_but_before_acceptance_denies(monkeypatch):
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    received = threading.Event()
    resume = threading.Event()
    original_read = approval_transport.read_message
    def blocked_read(sock):
        value = original_read(sock)
        received.set()
        if not resume.wait(timeout=2):
            raise RuntimeError("test synchronization timeout")
        return value
    try:
        host.settimeout(1)
        ui.settimeout(1)
        channel = BrokerUIChannel(host)
        monkeypatch.setattr(approval_transport, "read_message", blocked_read)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            assert received.wait(timeout=2)
            ui.close()
            resume.set()
            assert future.result(timeout=2) is None
        assert broker.accept_ui_response(card.request_id, card.payload_hash, True) is None
        assert not calls
    finally:
        resume.set()
        host.close()
        ui.close()


def test_peer_liveness_check_failure_denies_before_dispatch(monkeypatch):
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            assert grant is not None
            def fail_poll():
                raise OSError("poll unavailable")
            monkeypatch.setattr(approval_transport.select, "poll", fail_poll)
            broker.execute(grant, card.canonical_bytes, principal="fixture")
        assert not calls
    finally:
        channel.close()
        ui.close()


def test_peer_loss_revokes_other_unspent_grants_in_same_session():
    broker, first, calls = make_request()
    second = broker.create_request("test", {"value": "second"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            def obtain(card):
                future = pool.submit(channel.request, broker, card)
                assert card_from_message(read_message(ui)) == card
                send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
                return future.result(timeout=2)
            grant1, grant2 = obtain(first), obtain(second)
            assert grant1 is not None and grant2 is not None
            ui.shutdown(socket.SHUT_WR)
            broker.execute(grant1, first.canonical_bytes, principal="fixture")
            # Restoration of channel liveness is irrelevant: all other unspent
            # grants were burned when the lost peer was observed.
            assert channel._session.revoked
            broker.execute(grant2, second.canonical_bytes, principal="fixture")
        assert not calls
    finally:
        channel.close()
        ui.close()


@pytest.mark.parametrize("stage", ["target", "policy"])
def test_peer_loss_during_dispatch_recheck_prevents_action(stage):
    recheck_started = threading.Event()
    resume = threading.Event()
    calls = []
    seen = {"target": 0, "policy": 0}
    def check(kind):
        seen[kind] += 1
        if kind == stage and seen[kind] == 2:
            recheck_started.set()
            if not resume.wait(2):
                raise RuntimeError("test synchronization timeout")
    def target(_args):
        check("target")
        return "fixture"
    def policy(_args):
        check("policy")
        return True
    action = ActionSpec(validate=lambda a: a, target=target, may_display=policy,
                        execute=lambda a: calls.append(a), risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"value": "x"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            future = pool.submit(broker.execute, grant, card.canonical_bytes, principal="fixture")
            assert recheck_started.wait(2)
            ui.close()
            resume.set()
            future.result(timeout=2)
        assert not calls
    finally:
        resume.set()
        channel.close()
        ui.close()


def test_missing_peer_loss_capability_fails_closed(monkeypatch):
    broker, card, calls = make_request()
    host, ui = socket.socketpair()
    host.settimeout(1)
    ui.settimeout(1)
    channel = BrokerUIChannel(host)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(channel.request, broker, card)
            assert card_from_message(read_message(ui)) == card
            send_message(ui, {"request_id": card.request_id, "payload_hash": card.payload_hash, "decision": True})
            grant = future.result(timeout=2)
            assert grant is not None
            monkeypatch.delattr(approval_transport.select, "POLLRDHUP")
            broker.execute(grant, card.canonical_bytes, principal="fixture")
        assert not calls
    finally:
        channel.close()
        ui.close()
