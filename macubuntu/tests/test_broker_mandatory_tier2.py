"""Follow-up items 2 & 4: broker-only issuer key; broker-mandatory Tier-2.

- In broker mode the assistant process holds no issuer key: a same-process
  caller importing mint_approval_token cannot produce a token that verifies.
- Tier-2 tool calls deny when the broker is down or disabled.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import approval, tools  # noqa: E402


@pytest.fixture()
def broker_mode(monkeypatch):
    monkeypatch.setenv("CELINA_APPROVAL_BROKER_MODE", "1")
    monkeypatch.delenv("CELINA_APPROVAL_ISSUER_KEY", raising=False)
    monkeypatch.setattr(approval, "_trusted_issuer_available", lambda: True)


def test_assistant_cannot_mint_verifiable_token_in_broker_mode(broker_mode):
    args = {"path": "/tmp/safe.txt", "content": "forged-by-assistant"}
    token = approval.mint_approval_token("write_file", args)
    assert token.issuer_signature == ""
    ok, err = approval.verify_and_consume(token, "write_file", args)
    assert ok is False and "issuer signature" in err


def test_env_key_ignored_in_broker_mode(broker_mode, monkeypatch):
    """Even a leaked env key must not let the assistant mint in broker mode."""
    monkeypatch.setenv("CELINA_APPROVAL_ISSUER_KEY", "ab" * 32)
    args = {"path": "/tmp/safe.txt", "content": "x"}
    token = approval.mint_approval_token("write_file", args)
    ok, _ = approval.verify_and_consume(token, "write_file", args)
    assert ok is False


def test_broker_disabled_test_issuer_can_mint_and_verify(monkeypatch):
    """Positive control (legacy/test mode): provisioned key mints + verifies."""
    monkeypatch.delenv("CELINA_APPROVAL_BROKER_MODE", raising=False)
    monkeypatch.setenv("CELINA_APPROVAL_ISSUER_KEY", "cd" * 32)
    monkeypatch.setattr(approval, "_trusted_issuer_available", lambda: True)
    args = {"path": "/tmp/safe.txt", "content": "ok"}
    token = approval.mint_approval_token("write_file", args)
    ok, _ = approval.verify_and_consume(token, "write_file", args)
    assert ok is True


@pytest.mark.fail_closed_boundary
def test_tier2_denies_when_broker_disabled(tmp_path):
    target = tmp_path / "note.txt"
    res = tools.execute_tool(
        "write_file",
        {"path": str(target), "content": "nope"},
        approval_cb=lambda *_: True,
    )
    assert res.startswith("Denied:")
    assert "broker" in res
    assert not target.exists()


@pytest.mark.fail_closed_boundary
def test_tier2_denies_when_broker_down(monkeypatch, tmp_path):
    monkeypatch.setattr(approval, "approval_broker_available", lambda: False)
    target = tmp_path / "note2.txt"
    res = tools.execute_tool(
        "run_shell_command",
        {"command": "echo should-not-run"},
        approval_cb=lambda *_: True,
    )
    assert res.startswith("Denied:")
    assert "down or disabled" in res
    assert not target.exists()
