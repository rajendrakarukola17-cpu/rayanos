"""Broker payload resource limits; prototype tests, not isolation evidence."""
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker, ApprovalProtocolError, _snapshot
from celina_pkg.approval_transport import read_message, send_message


def test_snapshot_limits_total_string_bytes_before_copying_large_graph():
    # Each string and container is individually legal, but the aggregate is not.
    value = ["x" * 1024] * 65
    with pytest.raises(ApprovalProtocolError):
        _snapshot(value)


def test_snapshot_limits_expanded_nodes_in_shared_reference_graph():
    # Small in-memory DAG; naive recursive copying expands it exponentially.
    value = [None]
    for _ in range(6):
        value = [value] * 6
    with pytest.raises(ApprovalProtocolError):
        _snapshot(value)


def test_untrusted_payload_exceeding_aggregate_budget_never_reaches_validator():
    calls = []
    action = ActionSpec(validate=lambda args: calls.append("validate") or args,
                        target=lambda _: "fixture", may_display=lambda _: True,
                        execute=lambda _: calls.append("execute"), risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    with pytest.raises(ApprovalProtocolError):
        broker.create_request("test", {"data": ["x" * 1024] * 65}, principal="fixture")
    assert calls == []


def test_valid_large_card_and_transport_frame_still_round_trip():
    action = ActionSpec(validate=lambda args: args, target=lambda _: "fixture",
                        may_display=lambda _: True, execute=lambda args: args,
                        risk="test", scope="fixture")
    broker = ApprovalBroker({"test": action})
    card = broker.create_request("test", {"text": "x" * 15000}, principal="fixture")
    a, b = socket.socketpair()
    try:
        a.settimeout(1)
        b.settimeout(1)
        message = {"kind": "approval_request", "request_id": card.request_id,
                   "payload_hash": card.payload_hash, "payload": card.canonical_bytes.decode("ascii")}
        send_message(a, message)
        assert read_message(b) == message
    finally:
        a.close()
        b.close()


def test_aggregate_string_budget_counts_utf8_and_object_keys():
    assert len(_snapshot(["é" * 8192] * 4)) == 4  # exactly 65,536 UTF-8 bytes
    with pytest.raises(ApprovalProtocolError):
        _snapshot(["é" * 8192] * 4 + ["x"])
    keys = {f"{index:03d}" + "x" * 1021: None for index in range(65)}
    with pytest.raises(ApprovalProtocolError):
        _snapshot(keys)


def test_cycles_fail_and_small_shared_inputs_are_copied_independently():
    cycle = []
    cycle.append(cycle)
    with pytest.raises(ApprovalProtocolError):
        _snapshot(cycle)
    child = ["hello"]
    result = _snapshot([child, child])
    child.append("later")
    result[0].append("changed")
    assert result[1] == ["hello"]
