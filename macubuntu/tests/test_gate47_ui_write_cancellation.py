"""UI channel response cancellation, using socketpairs and fake blocked I/O."""
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import approval_transport
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker, ApprovalProtocolError
from celina_pkg.approval_transport import BrokerUIChannel, UIApprovalChannel


def make_broker(calls):
    spec = ActionSpec(validate=lambda x: x, target=lambda _: "fixture",
                      may_display=lambda _: True, execute=lambda x: calls.append(x),
                      risk="test", scope="fixture")
    return ApprovalBroker({"test": spec})


def test_close_interrupts_inflight_response_without_waiting_for_writer(monkeypatch):
    calls = []
    broker = make_broker(calls)
    card = broker.create_request("test", {"value": "hello"}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    sender = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    started = threading.Event()
    resume = threading.Event()
    closed = threading.Event()
    original_send = approval_transport.send_message

    def blocked_send(sock, message):
        if sock is ui:
            started.set()
            if not resume.wait(3):
                raise RuntimeError("test synchronization timeout")
        return original_send(sock, message)

    monkeypatch.setattr(approval_transport, "send_message", blocked_send)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            request = pool.submit(sender.request, broker, card)
            responder.receive()
            response = pool.submit(responder.respond, card.request_id, card.payload_hash, True)
            assert started.wait(2)
            def close_ui():
                responder.close()
                closed.set()
            closing = pool.submit(close_ui)
            closed_while_blocked = closed.wait(0.3)
            resume.set()
            closing.result(timeout=3)
            assert response.result(timeout=3) is False
            assert request.result(timeout=3) is None
            assert closed_while_blocked, "close waited on in-flight response"
            assert calls == []
    finally:
        resume.set()
        sender.close()
        responder.close()
        host.close()
        ui.close()


def test_second_receive_does_not_start_while_response_is_inflight(monkeypatch):
    calls = []
    broker = make_broker(calls)
    card = broker.create_request("test", {}, principal="fixture")
    host, ui = socket.socketpair()
    host.settimeout(2)
    ui.settimeout(2)
    sender = BrokerUIChannel(host)
    responder = UIApprovalChannel(ui)
    started = threading.Event()
    resume = threading.Event()
    second_read = threading.Event()
    receive_finished = threading.Event()
    original_send = approval_transport.send_message
    original_read = approval_transport.read_message
    def blocked_send(sock, message):
        if sock is ui:
            started.set()
            if not resume.wait(3):
                raise RuntimeError("test synchronization timeout")
        return original_send(sock, message)
    def observed_read(sock):
        if sock is ui:
            second_read.set()
            raise ApprovalProtocolError("unexpected concurrent receive")
        return original_read(sock)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            request = pool.submit(sender.request, broker, card)
            responder.receive()
            monkeypatch.setattr(approval_transport, "send_message", blocked_send)
            monkeypatch.setattr(approval_transport, "read_message", observed_read)
            response = pool.submit(responder.respond, card.request_id, card.payload_hash, False)
            assert started.wait(2)
            def receive_next():
                try:
                    return responder.receive()
                finally:
                    receive_finished.set()
            receive = pool.submit(receive_next)
            rejected_while_blocked = receive_finished.wait(0.3)
            invoked_read = second_read.is_set()
            resume.set()
            response.result(timeout=3)
            with pytest.raises(ApprovalProtocolError):
                receive.result(timeout=3)
            request.result(timeout=3)
            assert rejected_while_blocked, "concurrent receive waited on a stalled response"
            assert not invoked_read, "another receive entered socket I/O during response"
            assert calls == []
    finally:
        resume.set()
        sender.close()
        responder.close()
        host.close()
        ui.close()
