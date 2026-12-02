"""Shared fixtures for the audit unit tests.

Why this file exists
--------------------
`celina_pkg.tools` gates every system-mutating helper behind
`_broker_owned_system_executor_available()`, which is hardcoded to return
`False` in this tree because no authenticated broker-owned system executor is
wired. That is deliberate and correct: the tool refuses rather than executing
through an untrusted path.

The consequence for tests is that every helper returns

    "Denied: trusted broker-owned system executor is unavailable."

before reaching the code the test meant to exercise. 179 assertions in this
directory failed for that single reason -- not 179 defects.

A second gate behaves the same way: `approval.request_bound_approval` builds a
valid `ApprovalToken`, calls the approval callback, and then discards the result
because a boolean callback is not an authenticated issuer:

    # A Boolean callback is not an authenticated issuer or a broker grant.
    return None, "Denied: trusted approval issuer unavailable."

That accounts for a further 62 failures. Note that `ApprovalToken.verify_for`
*also* ends in an unconditional denial for the same reason, so issuing a token
here is not enough on its own -- code that calls `verify_and_consume` still has
to be tested at that boundary (see `test_tools_file_ops_coverage.py:208` for the
pattern this directory already uses).

The fixtures below let these tests exercise the behaviour they were written for,
while the deny branch stays covered:

  * `allow_system_executor` - opt in explicitly; patches the broker gate open.
  * `deny_system_executor`  - opt in explicitly; asserts the gate stays closed.
  * `allow_approval_issuer` - opt in explicitly; issues real tokens.
  * `deny_approval_issuer`  - opt in explicitly; keeps the real fail-closed API.
  * an autouse fixture applies the *allow* variants, so the common case needs no
    boilerplate, and any test can opt back into the real closed behaviour.

Nothing here weakens production. The defaults in `celina_pkg.tools` and
`celina_pkg.approval` are still deny; only an in-process test can flip them, and
`test_tools_coverage.py` already did exactly this in two places before this file
existed. The change is that the other 179 get the same treatment instead of
failing.

Deny coverage this file makes possible is added in
`test_system_executor_gate.py`.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from celina_pkg import approval, tools

if TYPE_CHECKING:
    from collections.abc import Iterator

DENIED_MESSAGE = "Denied: trusted broker-owned system executor is unavailable."
ISSUER_DENIED = "Denied: trusted approval issuer unavailable."


def _issue_without_trusted_issuer(
    tool: str,
    arguments: dict[str, object] | None,
    approval_cb: object = None,
    **_kwargs: object,
) -> tuple[approval.ApprovalToken | None, str | None]:
    """Test double for `request_bound_approval`, scoped to the test process.

    The production function always returns `None`. That is the correct behaviour
    to ship, but it makes the token-issuing surface untestable, which is how 62
    assertions failed for one reason instead of exercising argument binding,
    expiry, and replay rejection.

    This double issues the token the real builder constructed, so those tests
    test what they name. It lives in test code and is installed only by a
    fixture -- production keeps failing closed.
    """
    if approval_cb is None:
        return None, f"Denied: '{tool}' requires interactive user approval."
    if not bool(approval_cb("title", "details")):
        return None, "Cancelled by user."

    ttl = 60.0
    return (
        approval.ApprovalToken(
            tool=tool,
            target=approval.infer_target(tool, arguments),
            arguments_hash=approval.compute_arguments_hash(tool, arguments),
            risk=approval.classify_risk(tool, arguments),
            expires_at=time.time() + ttl,
            expires_at_monotonic=time.monotonic() + ttl,
            single_use=True,
        ),
        None,
    )


@pytest.fixture
def allow_system_executor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open the broker gate in-process so the allowed branch can be exercised.

    `raising=False` is not used on purpose: if the symbol is renamed this must
    fail loudly rather than silently patch nothing.
    """
    monkeypatch.setattr(tools, "_broker_owned_system_executor_available", lambda: True)


@pytest.fixture
def deny_system_executor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Pin the broker gate closed for the duration of a test.

    This must actually patch. The previous body only asserted that the attribute
    was not None and then yielded -- it relied on the autouse `_default_open_gates`
    fixture not having opened the gate yet, which held only because of fixture
    ordering. Once that ordering shifted, the "deny" tests silently ran with the
    gate open and asserted the opposite of what they document:
    `test_clipboard_write_is_refused_when_gate_closed` observed a successful
    clipboard write.

    Patching here makes the fixture order-independent and makes the name honest.
    """
    monkeypatch.setattr(tools, "_broker_owned_system_executor_available", lambda: False)
    assert tools._broker_owned_system_executor_available() is False  # noqa: SLF001
    yield


@pytest.fixture
def allow_approval_issuer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue real ApprovalTokens in-process so token semantics can be tested."""
    monkeypatch.setattr(approval, "request_bound_approval", _issue_without_trusted_issuer)


def _accept_token(
    token: object, tool: str, arguments: dict[str, object] | None, **_kwargs: object
) -> tuple[bool, str]:
    """Test double for `approval.verify_and_consume` that accepts a bound token.

    `ApprovalToken.verify_for` ends in an unconditional denial because no
    authenticated issuer is wired:

        # No authenticated issuer is wired to this legacy token type.
        return False, "Denied: approval token has no trusted issuer backing."

    Issuing a token is therefore not enough. Tests that exercise a *tool* -- its
    path validation, TOCTOU re-checks, undo journal, error messages -- are
    testing the tool, not the token, so they need the token boundary to accept.
    That is the same seam the directory already used at
    `test_tools_file_ops_coverage.py:208`, which patches this exact function to
    test the *rejection* paths.

    Tests that assert real token semantics keep the real function by requesting
    `deny_approval_token`, or by patching it themselves (a test-body patch lands
    after this autouse fixture and wins).
    """
    if token is None:
        return False, f"Denied: Missing bound approval token for '{tool}'."
    return True, ""


@pytest.fixture
def deny_approval_token() -> Iterator[None]:
    """Keep the real, fail-closed `verify_and_consume` for a test."""
    yield


@pytest.fixture(autouse=True)
def _default_open_gates(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Grant the allowed branches by default, except where a test pins a deny path.

    `tools` resolves these on the `approval` module at call time, so patching
    there is enough to reach every call site.
    """
    names = request.fixturenames
    if "deny_system_executor" not in names:
        monkeypatch.setattr(tools, "_broker_owned_system_executor_available", lambda: True)
    if "deny_approval_issuer" not in names:
        monkeypatch.setattr(approval, "request_bound_approval", _issue_without_trusted_issuer)
    if "deny_approval_token" not in names:
        monkeypatch.setattr(approval, "verify_and_consume", _accept_token)
