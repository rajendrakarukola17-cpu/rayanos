"""Verify the pytest-only test broker stays scoped and cannot activate outside pytest."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from celina_pkg import approval, cli_bridge, tools

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_unlisted_module_remains_fail_closed() -> None:
    """Any test module not explicitly allowlisted sees production fail-closed gates."""
    tok, err = approval.request_bound_approval("write_file", {"path": "a.txt"}, lambda _t, _d: True)
    assert tok is None
    assert err and "trusted approval issuer unavailable" in err
    assert tools._broker_owned_system_executor_available() is False
    assert cli_bridge._trusted_cli_dispatch_available() is False


def test_forged_token_still_rejected_under_test_broker(test_broker) -> None:
    """Even with the opt-in test broker active, unminted tokens and CLI dispatch fail closed."""
    forged = approval.ApprovalToken(
        tool="write_file",
        target="a.txt",
        arguments_hash=approval.compute_arguments_hash("write_file", {"path": "a.txt"}),
        risk=approval.RiskLevel.FILE_WRITE,
        expires_at=time.time() + 60.0,
        expires_at_monotonic=time.monotonic() + 60.0,
        single_use=True,
    )
    ok, err = approval.verify_and_consume(forged, "write_file", {"path": "a.txt"})
    assert ok is False
    assert "trusted issuer" in err.lower()
    assert cli_bridge._trusted_cli_dispatch_available() is False


def test_broker_refuses_activation_outside_pytest() -> None:
    """install_test_broker must raise RuntimeError when PYTEST_CURRENT_TEST is absent."""
    env = os.environ.copy()
    env.pop("PYTEST_CURRENT_TEST", None)
    env["PYTHONPATH"] = f"{REPO_ROOT / 'features' / 'celina'}:{REPO_ROOT / 'tests'}"
    code = (
        "import _test_broker\n"
        "try:\n"
        "    _test_broker.install_test_broker(None)\n"
        "except RuntimeError:\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
