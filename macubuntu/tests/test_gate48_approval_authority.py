# Copyright 2026 Celina contributors.
# ruff: noqa: INP001
"""Regression checks for unbacked legacy approvals; no real actuators."""

import time
from typing import TYPE_CHECKING

import pytest

pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import approval, documents, mcp_client
from celina_pkg.connectors.base import ActionResult, BaseConnector, ConnectorAction, ConnectorConfig

if TYPE_CHECKING:
    from pathlib import Path


def test_raw_token_and_true_callback_are_not_authority() -> None:
    """A raw token and a Boolean callback do not authorize a write."""
    args = {"path": "/fixture"}
    token = approval.ApprovalToken(
        tool="write_file", target="/fixture",
        arguments_hash=approval.compute_arguments_hash("write_file", args),
        risk=approval.RiskLevel.FILE_WRITE, expires_at=time.time() + 60,
        expires_at_monotonic=time.monotonic() + 60,
    )
    assert not token.verify_for("write_file", args)[0]
    assert not token.verify_and_consume_atomic("write_file", args)[0]
    assert not approval.verify_and_consume(token, "write_file", args)[0]
    minted, error = approval.request_bound_approval("write_file", args, lambda *_: True)
    assert minted is None
    assert error
    engine = approval.ApprovalEngine(lambda *_: True)
    assert not engine.request_sync(tool="write_file", arguments_hash="abc", context="fixture")


def test_connector_true_callback_does_not_execute_sensitive_fake() -> None:
    """A true connector callback does not invoke the supplied fake action."""
    class Connector(BaseConnector):
        def list_actions(self) -> list[ConnectorAction]:
            return [ConnectorAction("send", "fixture", {}, approval.RiskLevel.MESSAGE_SEND)]

    calls: list[str] = []
    connector = Connector(ConnectorConfig("fixture", "Fixture"), approval_cb=lambda *_: True)
    result = connector._with_approval(  # noqa: SLF001 -- exercise protected entry point
        "send", {"text": "fixture"}, lambda: (calls.append("fake") or ActionResult(success=True)),
    )
    assert not result.success
    assert not result.approved
    assert calls == []


def test_direct_document_creation_with_boolean_callback_does_not_write(
    tmp_path: "Path", monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unbacked document approval cannot create a temporary file."""
    target = tmp_path / "fixture.txt"
    monkeypatch.setattr(documents, "_is_within_home", lambda _path: True)
    monkeypatch.setattr(documents, "_is_blocked_path", lambda _path: False)
    result = documents.create_document(str(target), content="fixture", approval_cb=lambda *_: True)
    assert "denied" in result.lower()
    assert not target.exists()


def test_direct_mcp_enable_with_boolean_does_not_write(tmp_path: "Path") -> None:
    """A raw Boolean cannot enable an MCP server or create its config."""
    target = tmp_path / "mcp.json"
    with pytest.raises(PermissionError):
        mcp_client.add_mcp_server("fixture", ["/bin/echo"], cfg_path=target, approve=True)
    assert not target.exists()
