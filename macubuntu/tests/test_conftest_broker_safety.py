# Copyright 2026 Celina contributors.
"""Guardrails for the test-only trusted broker.

The fixture in ``tests/_test_broker.py`` makes ~200 behavioural tests reachable
by installing a fake trusted issuer *and* by translating the one refusal that
``ApprovalToken.verify_for`` emits for tokens that issuer minted. Both are real
capabilities, so the constraints that keep them test-only are asserted here
rather than trusted.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
CELINA_ROOT = REPO_ROOT / "features" / "celina"

#: A minimal pytest session exercising the cross-test boundary the fixture must
#: respect: a patched test, then an opted-out one.
LEAK_PROBE_SOURCE = '''\
"""Probe: does the fake issuer leak into an opted-out test?"""
import time

import pytest

from celina_pkg import approval
from tests._test_broker import _MINTED_TOKENS


def _token(arguments):
    return approval.ApprovalToken(
        tool="type_text",
        target="desktop",
        arguments_hash=approval.compute_arguments_hash("type_text", arguments),
        risk=approval.RiskLevel.DESKTOP_INPUT,
        expires_at=time.time() + 60,
        expires_at_monotonic=time.monotonic() + 60,
    )


def test_a_patched_test_accepts_a_minted_token(trusted_broker):
    assert trusted_broker is not None
    token = _token({"text": "x"})
    _MINTED_TOKENS[id(token)] = token
    ok, reason = token.verify_for("type_text", {"text": "x"})
    assert ok, reason


@pytest.mark.real_fail_closed
def test_b_opted_out_test_must_still_see_the_denial(trusted_broker):
    assert trusted_broker is None, "opt-out did not suppress the fake broker"
    token = _token({"text": "x"})
    _MINTED_TOKENS[id(token)] = token
    ok, reason = token.verify_for("type_text", {"text": "x"})
    assert not ok, "LEAK: test_a's verify_for override survived into test_b"
    assert reason == "Denied: approval token has no trusted issuer backing."
'''


def _subprocess_env() -> dict[str, str]:
    """Production-like env: nothing inherited from this pytest session.

    Inheriting the parent's ``PYTEST_VERSION`` would make every subprocess look
    like it was already inside a session, which would defeat the import-guard
    probes below.
    """
    return {"PYTHONPATH": f"{REPO_ROOT}:{CELINA_ROOT}", "PATH": "/usr/bin:/bin"}


def _run_python(script: str, *, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        timeout=timeout,
        check=False,
    )


def _run_pytest(cwd: Path, target: Path, *, timeout: int = 180) -> subprocess.CompletedProcess:
    """Run pytest on a probe file with the fixture loaded explicitly.

    The probe lives in ``tmp_path`` (outside the repo), so ``tests/conftest.py``
    is not collected for it. Loading ``tests._test_broker`` via ``-p`` is what
    registers ``trusted_broker`` there.
    """
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests._test_broker",
            "-c",
            str(REPO_ROOT / "pytest.ini"),
            str(target),
        ],
        capture_output=True,
        text=True,
        env=_subprocess_env(),
        cwd=str(cwd),
        timeout=timeout,
        check=False,
    )


# ---------------------------------------------------------------------------
# The fixture cannot exist outside a pytest session.
# ---------------------------------------------------------------------------
def test_fixture_cannot_be_imported_outside_a_pytest_session() -> None:
    """A plain interpreter must not be able to activate the fake broker.

    ``pytest`` is importable in every dev venv, so the guard must key on state
    that only a live session sets (``PYTEST_VERSION``) and never on
    ``import pytest``. An earlier version of this guard used the latter and
    silently allowed the import.
    """
    result = _run_python(
        "import pytest\n"  # deliberately emulates a dev-venv script
        "try:\n"
        "    import tests._test_broker\n"
        "except RuntimeError:\n"
        "    print('BLOCKED')\n"
        "else:\n"
        "    print('ALLOWED')\n"
    )
    assert "BLOCKED" in result.stdout, (
        "tests/_test_broker.py was importable outside a pytest session; the "
        f"test-only broker could leak into production paths.\nstdout={result.stdout!r}"
    )


def test_verify_for_override_cannot_activate_outside_pytest() -> None:
    """Importing the module outside a session must not touch production code."""
    result = _run_python(
        "import pytest\n"
        "from celina_pkg import approval\n"
        "before = approval.ApprovalToken.verify_for\n"
        "try:\n"
        "    import tests._test_broker\n"
        "except RuntimeError:\n"
        "    print('BLOCKED')\n"
        "else:\n"
        "    print('ALLOWED')\n"
        "print('UNCHANGED' if approval.ApprovalToken.verify_for is before else 'MUTATED')\n"
    )
    assert "BLOCKED" in result.stdout, result.stdout + result.stderr[-800:]
    assert "MUTATED" not in result.stdout, "importing the module changed production behaviour"


def test_production_package_never_imports_the_test_broker() -> None:
    """No module under features/celina may reference the test fixture."""
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in CELINA_ROOT.rglob("*.py")
        if "_test_broker" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == [], f"production code references the test broker: {offenders}"


# ---------------------------------------------------------------------------
# The opt-out set is the only thing keeping fail-closed tests honest.
# ---------------------------------------------------------------------------
def test_real_fail_closed_marker_is_registered() -> None:
    from tests._test_broker import FAIL_CLOSED_MODULES, REAL_FAIL_CLOSED

    assert REAL_FAIL_CLOSED == "real_fail_closed"
    # These prove production fails closed. If they were missing from the set the
    # autouse fixture would hand them a working broker and their denials would
    # pass for the wrong reason -- exactly the regression found during review.
    expected = {
        "test_gate47_approval_findings",
        "test_gate47_autonomy_dispatch",
        "test_gate47_direct_system_tool_guard",
        "test_gate47_fast_intent_guard",
        "test_everyday_trainer_broker_readiness",
        "test_visual_intelligence_approval_fail_closed",
        "test_mcp_explicit_allow_fail_closed",
        "test_gate48_approval_authority",
    }
    assert expected <= FAIL_CLOSED_MODULES


@pytest.mark.real_fail_closed
def test_marker_opts_out_of_the_fake_broker(trusted_broker) -> None:
    """Under the marker, no fake issuer object is installed."""
    assert trusted_broker is None

    from celina_pkg import approval

    token, error = approval.request_bound_approval("type_text", {"text": "x"}, lambda *_: True)
    assert token is None
    assert "trusted approval issuer unavailable" in error


# ---------------------------------------------------------------------------
# The override is an issuer, not a verifier bypass.
# ---------------------------------------------------------------------------
def test_fake_issuer_mints_tokens_that_still_bind_arguments(trusted_broker) -> None:
    from celina_pkg import approval

    assert trusted_broker is not None
    token, error = approval.request_bound_approval("type_text", {"text": "hello"}, lambda *_: True)
    assert error is None
    assert token is not None

    ok, _reason = token.verify_for("type_text", {"text": "tampered"})
    assert not ok


@pytest.mark.real_fail_closed
def test_production_verify_for_still_denies_under_the_opt_out(trusted_broker) -> None:
    """Under the marker, even a plausible token gets the real refusal."""
    import time

    from celina_pkg import approval

    assert trusted_broker is None
    token = approval.ApprovalToken(
        tool="type_text",
        target="desktop",
        arguments_hash=approval.compute_arguments_hash("type_text", {"text": "x"}),
        risk=approval.RiskLevel.DESKTOP_INPUT,
        expires_at=time.time() + 60,
        expires_at_monotonic=time.monotonic() + 60,
        single_use=True,
    )
    ok, reason = token.verify_for("type_text", {"text": "x"})
    assert not ok
    assert reason == "Denied: approval token has no trusted issuer backing."


def test_unbacked_token_is_still_denied_while_the_patch_is_active(trusted_broker) -> None:
    """The override is scoped to tokens the fake issuer minted -- nothing else."""
    import time

    from celina_pkg import approval

    assert trusted_broker is not None
    rogue = approval.ApprovalToken(
        tool="type_text",
        target="desktop",
        arguments_hash=approval.compute_arguments_hash("type_text", {"text": "x"}),
        risk=approval.RiskLevel.DESKTOP_INPUT,
        expires_at=time.time() + 60,
        expires_at_monotonic=time.monotonic() + 60,
        single_use=True,
    )
    ok, reason = rogue.verify_for("type_text", {"text": "x"})
    assert not ok, "an unbacked token was accepted while the test override was active"
    assert reason == "Denied: approval token has no trusted issuer backing."


def test_override_keeps_argument_binding_expiry_and_single_use() -> None:
    """Only the issuer refusal is translated; every other check is original."""
    from celina_pkg import approval

    token, err = approval.request_bound_approval("type_text", {"text": "hello"}, lambda *_: True)
    assert err is None and token is not None

    ok, reason = token.verify_for("type_text", {"text": "tampered"})
    assert not ok and "arguments changed" in reason

    ok, reason = token.verify_for("run_shell_command", {"text": "hello"})
    assert not ok and "mismatch" in reason.lower()

    ok, reason = token.verify_for(
        "type_text", {"text": "hello"}, now=token.expires_at_monotonic + 1
    )
    assert not ok and "expired" in reason.lower()

    ok, consume_err = token.verify_and_consume_atomic("type_text", {"text": "hello"})
    assert ok, consume_err
    ok, reason = token.verify_for("type_text", {"text": "hello"})
    assert not ok and "consumed" in reason.lower()


# ---------------------------------------------------------------------------
# The override is installed per test and removed afterwards.
# ---------------------------------------------------------------------------
def test_override_is_installed_for_the_duration_of_a_test(trusted_broker) -> None:
    from tests._test_broker import _ORIGINAL_VERIFY_FOR

    from celina_pkg import approval

    assert trusted_broker is not None
    assert approval.ApprovalToken.verify_for is not _ORIGINAL_VERIFY_FOR, (
        "fixture should have installed the guarded verify_for"
    )
    assert getattr(approval.ApprovalToken.verify_for, "_celina_test_only_override", False)


def test_override_does_not_leak_into_the_next_test(tmp_path) -> None:
    """A patched test must not make a following opted-out test pass.

    Restoration cannot be observed from inside a second fixture-using test: the
    autouse fixture is legitimately active there too, so it is *supposed* to be
    patched. The leak to rule out is a patched test's override surviving into a
    test that opted out, and that boundary needs a fresh session.
    """
    (tmp_path / "test_leak_probe.py").write_text(LEAK_PROBE_SOURCE, encoding="utf-8")
    result = _run_pytest(tmp_path, tmp_path / "test_leak_probe.py")
    assert result.returncode == 0, (
        "test-only verify_for override leaked past its test (or was never "
        f"installed):\n{result.stdout[-3000:]}\n{result.stderr[-1500:]}"
    )


def test_pytest_ini_is_the_configuration_the_probes_use() -> None:
    """The subprocess probes point ``-c`` at the real pytest.ini."""
    ini = REPO_ROOT / "pytest.ini"
    assert ini.is_file()
    assert "testpaths" in ini.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Guards for the connector approval-gate patch (item 6).
# ---------------------------------------------------------------------------
def _gate(approved: object = True):
    from celina_pkg.connectors.base import AllowDenyGate

    return AllowDenyGate(approval_cb=(lambda *_a, **_k: approved))


def test_connector_gate_grants_when_the_user_approves(trusted_broker) -> None:
    """With the broker present, an approving user gets a real grant."""
    from celina_pkg.connectors.base import RiskLevel

    assert trusted_broker is not None
    assert _gate().request_approval("send_email", "conn", RiskLevel.SECURITY_SENSITIVE, {}) is True


def test_connector_gate_still_denies_without_a_callback(trusted_broker) -> None:
    """No callback means no approver, so no grant -- even with a broker."""
    from celina_pkg.connectors.base import AllowDenyGate, RiskLevel

    assert trusted_broker is not None
    gate = AllowDenyGate(approval_cb=None)
    assert gate.request_approval("send_email", "conn", RiskLevel.SECURITY_SENSITIVE, {}) is False


def test_connector_gate_still_denies_when_the_callback_refuses(trusted_broker) -> None:
    from celina_pkg.connectors.base import RiskLevel

    assert trusted_broker is not None
    assert _gate(False).request_approval("x", "conn", RiskLevel.SECURITY_SENSITIVE, {}) is False


def test_connector_gate_fails_closed_when_the_callback_raises(trusted_broker) -> None:
    from celina_pkg.connectors.base import AllowDenyGate, RiskLevel

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    assert trusted_broker is not None
    gate = AllowDenyGate(approval_cb=boom)
    assert gate.request_approval("x", "conn", RiskLevel.SECURITY_SENSITIVE, {}) is False


@pytest.mark.real_fail_closed
def test_connector_gate_denies_under_the_opt_out(trusted_broker) -> None:
    """The opt-out reaches these gates too, not just verify_for."""
    from celina_pkg.connectors.base import RiskLevel

    assert trusted_broker is None
    assert (
        _gate(True).request_approval("send_email", "conn", RiskLevel.SECURITY_SENSITIVE, {})
        is False
    )


@pytest.mark.real_fail_closed
def test_resolve_pending_denies_under_the_opt_out(trusted_broker) -> None:
    from celina_pkg.connectors.base import AllowDenyGate

    assert trusted_broker is None
    gate = AllowDenyGate(approval_cb=lambda *_a, **_k: True)
    gate.register_pending("p1", {"name": "send_email"})
    assert gate.resolve_pending("p1", True) is None


def test_resolve_pending_grants_with_the_broker_and_pops(trusted_broker) -> None:
    from celina_pkg.connectors.base import AllowDenyGate

    assert trusted_broker is not None
    gate = AllowDenyGate(approval_cb=lambda *_a, **_k: True)
    action = {"name": "send_email", "to": "a@b.com"}
    gate.register_pending("p2", action)
    assert gate.resolve_pending("p2", True) == action
    # The production side effect (removing the pending entry) must survive.
    assert gate.resolve_pending("p2", True) is None


def test_connector_gate_denies_outside_pytest() -> None:
    """A plain process must see the production denial, not the test grant."""
    script = (
        "from celina_pkg.connectors.base import AllowDenyGate, RiskLevel\n"
        "g = AllowDenyGate(approval_cb=lambda *a, **k: True)\n"
        "print('APPROVED' if g.request_approval('x','c',RiskLevel.SECURITY_SENSITIVE,{}) else 'DENIED')\n"
        "g.register_pending('p', {'n': 1})\n"
        "print('GRANTED' if g.resolve_pending('p', True) else 'DENIED')\n"
    )
    result = _run_python(script)
    assert "APPROVED" not in result.stdout, result.stdout + result.stderr[-600:]
    assert "GRANTED" not in result.stdout, result.stdout + result.stderr[-600:]
    assert result.stdout.count("DENIED") == 2
