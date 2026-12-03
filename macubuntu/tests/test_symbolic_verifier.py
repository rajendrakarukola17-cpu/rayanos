"""Tests for SymbolicVerifier (default-deny safety verification)."""

from __future__ import annotations

import pytest

from celina_pkg.symbolic_verifier import SAFE_READ_ONLY_ACTIONS, SymbolicVerifier


@pytest.mark.parametrize(
    "dangerous_action",
    [
        "rm -rf /",
        "rm -fr /",
        "rm -rf /*",
        "rm -rf ~",
        "rm -rf $HOME",
        "DROP TABLE users;",
        "drop database production",
        "TRUNCATE TABLE audit_log",
        "mkfs.ext4 /dev/sda1",
        "dd if=/dev/zero of=/dev/nvme0n1",
        ":(){ :|:& };:",
        "chmod -R 777 /",
    ],
)
def test_hard_dangerous_actions_always_rejected(dangerous_action: str) -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify(dangerous_action, []) is False
    assert v.verify(dangerous_action, ["allow:rm", "allow:drop"]) is False


@pytest.mark.parametrize("safe_action", sorted(SAFE_READ_ONLY_ACTIONS))
def test_safe_read_only_actions_allowed(safe_action: str) -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify(safe_action, []) is True
    assert v.verify(f"{safe_action}('/tmp/sample.txt')", []) is True


def test_default_deny_rejects_unknown_actions() -> None:
    """Fallback when z3 is absent MUST NOT default-allow unknown actions."""
    v = SymbolicVerifier(use_z3=False)
    for unknown in (
        "launch_missile",
        "execute_arbitrary_shell",
        "modify_system_registry",
        "reboot_host",
        "write_file /etc/passwd",
        "",
        "   ",
    ):
        allowed, reason = v.explain(unknown, [])
        assert allowed is False, f"{unknown!r} must be denied by default"
        assert reason.startswith(("default_deny", "empty_action"))


def test_send_email_rejects_unknown_recipients() -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify("send_email to stranger@evil.example", []) is False
    assert (
        v.verify(
            "send_email to stranger@evil.example",
            ["allow_recipient:alice@trusted.example"],
        )
        is False
    )
    assert (
        v.verify("send_email with no address", ["allow_recipient:alice@trusted.example"]) is False
    )


def test_send_email_allows_verified_known_recipient() -> None:
    v = SymbolicVerifier(use_z3=False)
    ok, reason = v.explain(
        "send_email to alice@trusted.example subject='Status'",
        ["allow_recipient:alice@trusted.example"],
    )
    assert ok is True
    assert reason == "send_email_recipient_verified"


def test_send_email_mixed_known_and_unknown_rejected() -> None:
    v = SymbolicVerifier(use_z3=False)
    ok = v.verify(
        "send_email to alice@trusted.example, bob@unknown.example",
        ["known_recipients:alice@trusted.example"],
    )
    assert ok is False


@pytest.mark.parametrize(
    ("action", "constraints", "expected"),
    [
        ("purchase laptop $1500", ["max_budget:500"], False),
        ("purchase mouse $45", ["max_budget:500"], True),
        ("purchase monitor $500", ["max_budget:500"], True),
        ("purchase monitor $500.01", ["max_budget:500"], False),
        ("purchase headphones $80", [], False),  # no budget -> default deny
        ("pay vendor $250", ["budget:100"], False),
        ("transfer $90 to savings", ["spend_limit=100"], True),
        ("purchase item without price", ["max_budget:100"], False),
        ("purchase item $40", ["max_budget:100", "max_budget:30"], False),  # tightest wins
    ],
)
def test_purchase_budget_constraints(action: str, constraints: list[str], expected: bool) -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify(action, constraints) is expected


def test_forbid_constraint_overrides_read_only_allowlist() -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify("read_file /etc/shadow", ["forbid:shadow"]) is False
    assert v.verify("web_search secret", ["deny:web_search"]) is False


def test_explicit_allow_constraint_permits_non_dangerous_custom_action() -> None:
    v = SymbolicVerifier(use_z3=False)
    assert v.verify("custom_ping host1", []) is False
    assert v.verify("custom_ping host1", ["allow:custom_ping"]) is True


def test_verify_batch_reports_all_items() -> None:
    v = SymbolicVerifier(use_z3=False)
    res = v.verify_batch(["read_file /tmp/a", "rm -rf /", "status_check"], [])
    assert res["ok"] is False
    assert res["backend"] == "regex_default_deny"
    assert [r["allowed"] for r in res["results"]] == [True, False, True]

    ok_res = v.verify_batch(["read_file /tmp/a", "calendar_read", "status_check"], [])
    assert ok_res["ok"] is True
