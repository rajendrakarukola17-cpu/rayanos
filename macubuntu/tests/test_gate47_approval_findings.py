"""Offline approval checks and explicit demonstrations of unresolved trust gaps."""
import pytest
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import approval
from celina_pkg.approval_broker import ActionSpec, ApprovalBroker
from celina_pkg.approval_transport import validate_card_for_display

pytestmark = pytest.mark.fail_closed_boundary


def test_token_checks_execution_arguments_and_is_single_use():
    """The unwired prototype binds exact bytes and consumes a fake action once."""
    calls = []
    spec = ActionSpec(validate=lambda args: args, target=lambda _: "fixture",
                      may_display=lambda _: True, execute=lambda args: calls.append(args) or "ok",
                      risk="desktop_input", scope="fixture")
    gate = ApprovalBroker({"type_text": spec})
    card = gate.create_request("type_text", {"text": "hello"}, principal="test-only")
    display = validate_card_for_display(card)
    assert card.payload_hash in display and card.canonical_bytes.decode("ascii") in display
    grant = gate.accept_ui_response(card.request_id, card.payload_hash, True)
    changed = card.canonical_bytes.replace(b"hello", b"changed")
    assert gate.execute(grant, changed, principal="test-only") is None
    assert not calls
    card = gate.create_request("type_text", {"text": "hello"}, principal="test-only")
    grant = gate.accept_ui_response(card.request_id, card.payload_hash, True)
    assert gate.execute(grant, card.canonical_bytes, principal="test-only") == "ok"
    assert gate.execute(grant, card.canonical_bytes, principal="test-only") is None
    assert calls == [{"text": "hello"}]


def test_card_preview_can_omit_argument_content_and_hash():
    details = []
    args = {"text": "x" * 500}
    token, error = approval.request_bound_approval("type_text", args, lambda title, detail: details.append(detail) or True,
                                                   extra_warning="warning " * 100)
    assert token is None and "trusted approval issuer unavailable" in error
    assert approval.compute_arguments_hash("type_text", args)[:16] not in details[0][:500]
    assert "x" * 500 not in details[0]


def test_directly_constructed_unsigned_token_is_rejected_without_callback():
    args = {"text": "forged"}
    token = approval.ApprovalToken(tool="type_text", target="desktop",
        arguments_hash=approval.compute_arguments_hash("type_text", args),
        risk=approval.RiskLevel.SECURITY_SENSITIVE,
        expires_at=time.time() + 60, expires_at_monotonic=time.monotonic() + 60)
    assert not approval.verify_and_consume(token, "type_text", args)[0]
