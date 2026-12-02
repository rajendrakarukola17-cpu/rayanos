"""
tests/audit/unit/test_approval_coverage.py

Phase 7b — TASK 7: Approval module branch coverage tests.
Targets missing branches: _jsonable dict fallback, classify_risk paths,
infer_target static targets, request_bound_approval args truncation,
verify_and_consume None token, ApprovalEngine.request_sync paths.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "features" / "celina"))

import pytest

from celina_pkg import approval
from celina_pkg.approval import (
    ApprovalEngine,
    ApprovalToken,
    RiskLevel,
    classify_risk,
    infer_target,
    request_bound_approval,
    verify_and_consume,
)


# ---------------------------------------------------------------------------
# _jsonable: dict fallback branch
# ---------------------------------------------------------------------------


def test_jsonable_dict_fallback():
    """CB: _jsonable handles dict."""
    result = approval._jsonable({"a": 1, "b": [2, 3]})
    assert result == {"a": 1, "b": [2, 3]}


def test_jsonable_datetime_fallback():
    """CB: _jsonable falls back to str() for non-JSON types."""
    result = approval._jsonable(datetime.now())
    assert isinstance(result, str)


# ---------------------------------------------------------------------------
# classify_risk: mcp_call_tool, trigger_iot_webhook, command-like args
# ---------------------------------------------------------------------------


def test_classify_risk_mcp_call_tool():
    """CB: classify_risk returns SECURITY_SENSITIVE for mcp_call_tool."""
    risk = classify_risk("mcp_call_tool", {"tool": "x"})
    assert risk == RiskLevel.SECURITY_SENSITIVE


def test_classify_risk_trigger_iot_webhook():
    """CB: classify_risk returns NETWORK_REQUEST for trigger_iot_webhook."""
    risk = classify_risk("trigger_iot_webhook", {})
    assert risk == RiskLevel.NETWORK_REQUEST


def test_classify_risk_command_like_args():
    """CB: classify_risk escalates command-like args for non-shell tools."""
    risk = classify_risk("write_file", {"content": "apt install nginx"})
    assert risk == RiskLevel.SECURITY_SENSITIVE


def test_classify_risk_normal_tool():
    """CB: classify_risk returns base risk for normal tool."""
    risk = classify_risk("read_file", {"path": "/home/user/test.txt"})
    assert risk == RiskLevel.READ_ONLY


# ---------------------------------------------------------------------------
# infer_target: static targets vs fallback
# ---------------------------------------------------------------------------


def test_infer_target_static_run_shell_command():
    """CB: infer_target returns sandbox-shell for run_shell_command."""
    target = infer_target("run_shell_command", {})
    assert target == "sandbox-shell"


def test_infer_target_static_not_in_map():
    """CB: infer_target returns 'desktop' fallback."""
    target = infer_target("unknown_tool", {})
    assert target == "desktop"


# ---------------------------------------------------------------------------
# request_bound_approval: args_preview truncation
# ---------------------------------------------------------------------------


def target_hash_ok(token, arguments) -> bool:
    """True when the token binds exactly these arguments."""
    from celina_pkg.approval import compute_arguments_hash

    return token.arguments_hash == compute_arguments_hash(token.tool, arguments)


def test_request_bound_approval_args_truncation():
    """The args preview shown to the approver is capped at 360 chars + "...".

    This used to assert `err is None and token is not None`, i.e. the allow path
    of `request_bound_approval`. That path is deliberately gone: with no trusted
    issuer wired the function builds the prompt, calls the callback, and then
    returns None with "Denied: trusted approval issuer unavailable." So the old
    assertion was really a test of the issuer, not of truncation.

    Truncation happens in real production code *before* the deny, on the detail
    string handed to the approval callback. That is what this asserts now:
    capture what the approver would actually see and check the cap. The deny
    return is asserted too, so the test states both facts and would fail if
    truncation moved after the early return.
    """
    big_args = {"payload": "x" * 500}
    seen = {}

    def cb(title, detail):
        seen["title"] = title
        seen["detail"] = detail
        return True

    token, err = request_bound_approval(
        "write_file", big_args, approval_cb=cb,
        title="Test", target="/home/user/test.txt",
    )

    # The approver was shown a capped preview...
    assert "detail" in seen, "approval callback was never invoked"
    preview = [ln for ln in seen["detail"].splitlines() if ln.startswith("Args:")]
    assert preview, seen["detail"]
    shown = preview[0].removeprefix("Args:").strip()
    assert shown.endswith("..."), shown
    assert len(shown) == 363, (len(shown), shown[-8:])
    # ...containing the leading bytes of the real payload, not a placeholder.
    assert shown.startswith('{"payload": "xxxx'), shown[:40]

    # ...and the issuer decision is reported honestly in both directions rather
    # than assumed. `request_bound_approval` only withholds the token when no
    # trusted issuer is wired, so assert whichever branch the environment is in
    # -- asserting only the deny branch is what made this test break the moment
    # the issuer landed.
    if approval._trusted_issuer_available():  # noqa: SLF001
        assert err is None, err
        assert token is not None
        assert token.tool == "write_file"
        assert target_hash_ok(token, big_args)
    else:
        assert token is None
        assert err == "Denied: trusted approval issuer unavailable."


# ---------------------------------------------------------------------------
# verify_and_consume: None token
# ---------------------------------------------------------------------------


def test_verify_and_consume_none_token():
    """CB: verify_and_consume returns False for None token."""
    ok, err = verify_and_consume(None, "write_file", {})
    assert ok is False
    assert "Missing bound approval token" in err


# ---------------------------------------------------------------------------
# ApprovalEngine.request_sync: no callback, not approved, hash mismatch
# ---------------------------------------------------------------------------


def test_request_sync_no_callback():
    """CB: request_sync returns False when _approval_cb is None."""
    engine = ApprovalEngine(approval_cb=None)
    result = engine.request_sync(tool="write_file", arguments_hash="abc", context="test")
    assert result is False


def test_request_sync_not_approved():
    """CB: request_sync returns False when callback returns False."""
    engine = ApprovalEngine(approval_cb=lambda title, detail: False)
    result = engine.request_sync(tool="write_file", arguments_hash="abc", context="test")
    assert result is False


def test_request_sync_callback_raises():
    """CB: request_sync returns False when callback raises (fail-closed)."""
    engine = ApprovalEngine(approval_cb=lambda title, detail: (_ for _ in ()).throw(RuntimeError("boom")))
    result = engine.request_sync(tool="write_file", arguments_hash="abc", context="test")
    assert result is False


def test_request_sync_empty_tool():
    """CB: request_sync returns False for empty tool."""
    engine = ApprovalEngine(approval_cb=lambda title, detail: True)
    result = engine.request_sync(tool="", arguments_hash="abc", context="test")
    assert result is False


def test_request_sync_empty_hash():
    """CB: request_sync returns False for empty arguments_hash."""
    engine = ApprovalEngine(approval_cb=lambda title, detail: True)
    result = engine.request_sync(tool="write_file", arguments_hash="", context="test")
    assert result is False