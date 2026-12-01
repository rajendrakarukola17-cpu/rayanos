"""New worker protocol tests; private socketpairs and fake actions only."""
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker, ApprovalProtocolError
from celina_pkg.approval_transport import BrokerUIChannel, UIApprovalChannel, read_message, send_message
from celina_pkg.approval_worker import WorkerApprovalServer


def make_server(execute):
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                      execute=execute, risk="test", scope="fixture")
    broker = ApprovalBroker({"test": spec})
    host_worker, worker = socket.socketpair()
    host_ui, ui = socket.socketpair()
    for sock in (host_worker, worker, host_ui, ui):
        sock.settimeout(2)
    server = WorkerApprovalServer(broker, host_worker, host_ui, principal="trusted-fixture")
    reviewer = UIApprovalChannel(ui)
    return broker, server, worker, reviewer


def request(number=1, *, tool="test", arguments=None):
    return {"kind": "execute", "request_id": f"{number:064x}",
            "tool": tool, "arguments": arguments or {}}


def cleanup(server, worker, reviewer):
    worker.close()
    reviewer.close()
    server.close()


def test_worker_action_uses_separate_ui_and_broker_owned_arguments():
    calls = []
    broker, server, worker, reviewer = make_server(lambda x: calls.append(x) or "done")
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            payload = request(arguments={"message": "hello"})
            send_message(worker, payload)
            card = reviewer.receive()
            assert card.card.canonical_bytes.decode("ascii") in card.display_text
            assert reviewer.respond(card.card.request_id, card.card.payload_hash, True)
            reply = read_message(worker)
            assert reply == {"kind": "result", "request_id": payload["request_id"],
                             "status": "returned", "value": "done"}
            assert calls == [{"message": "hello"}]
            assert not broker._grants
            cleanup(server, worker, reviewer)
            running.result(timeout=3)
    finally:
        cleanup(server, worker, reviewer)


def test_denial_does_not_actuate_and_replayed_worker_id_closes_session():
    calls = []
    _, server, worker, reviewer = make_server(lambda x: calls.append(x))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            payload = request()
            send_message(worker, payload)
            card = reviewer.receive()
            assert reviewer.respond(card.card.request_id, card.card.payload_hash, False)
            assert read_message(worker)["status"] == "not_dispatched"
            send_message(worker, payload)
            assert worker.recv(1) == b""
            running.result(timeout=3)
        assert calls == []
    finally:
        cleanup(server, worker, reviewer)


def test_worker_cannot_send_ui_decision_or_grant():
    calls = []
    _, server, worker, reviewer = make_server(lambda x: calls.append(x))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            send_message(worker, {"kind": "approval_response", "request_id": "a" * 64,
                                  "payload_hash": "b" * 64, "decision": True})
            assert worker.recv(1) == b""
            running.result(timeout=3)
        assert calls == []
    finally:
        cleanup(server, worker, reviewer)


def test_worker_disconnect_during_review_cancels_before_dispatch():
    calls = []
    broker, server, worker, reviewer = make_server(lambda x: calls.append(x))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            send_message(worker, request())
            card = reviewer.receive()
            worker.close()
            running.result(timeout=3)
            assert not reviewer.respond(card.card.request_id, card.card.payload_hash, True)
        assert calls == [] and not broker._grants
    finally:
        cleanup(server, worker, reviewer)


def test_pipelined_worker_request_cancels_inflight_review():
    calls = []
    _, server, worker, reviewer = make_server(lambda x: calls.append(x))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            send_message(worker, request(1))
            card = reviewer.receive()
            send_message(worker, request(2))
            running.result(timeout=3)
            assert not reviewer.respond(card.card.request_id, card.card.payload_hash, True)
        assert calls == []
    finally:
        cleanup(server, worker, reviewer)


def test_non_json_result_is_not_misreported_as_action_denial():
    calls = []
    def action(x):
        calls.append(x)
        return object()
    _, server, worker, reviewer = make_server(action)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            send_message(worker, request())
            card = reviewer.receive()
            assert reviewer.respond(card.card.request_id, card.card.payload_hash, True)
            reply = read_message(worker)
            assert reply["status"] == "returned_without_value" and "value" not in reply
            assert calls == [{}]
            cleanup(server, worker, reviewer)
            running.result(timeout=3)
    finally:
        cleanup(server, worker, reviewer)


def test_action_exception_reports_unknown_not_denied_even_for_protocol_error():
    calls = []
    def action(x):
        calls.append(x)
        raise ApprovalProtocolError("after side effect")
    broker, server, worker, reviewer = make_server(action)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(server.serve)
            send_message(worker, request())
            card = reviewer.receive()
            assert reviewer.respond(card.card.request_id, card.card.payload_hash, True)
            reply = read_message(worker)
            assert reply["status"] == "outcome_unknown" and "value" not in reply
            assert calls == [{}] and not broker._grants
            cleanup(server, worker, reviewer)
            running.result(timeout=3)
    finally:
        cleanup(server, worker, reviewer)


def test_invalid_auxiliary_probe_and_same_socket_are_rejected():
    a, b = socket.socketpair()
    a.settimeout(1)
    b.settimeout(1)
    action = ActionSpec(validate=lambda x: x, target=lambda _: "fixture", may_display=lambda _: True,
                        execute=lambda _: None, risk="test", scope="fixture")
    try:
        with pytest.raises(ValueError):
            BrokerUIChannel(a, auxiliary_alive=123)
        with pytest.raises(ApprovalProtocolError):
            WorkerApprovalServer(ApprovalBroker({"test": action}), a, a, principal="fixture")
    finally:
        a.close()
        b.close()
