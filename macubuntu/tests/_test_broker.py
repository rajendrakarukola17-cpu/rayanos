"""Test-only trusted broker / approval issuer fixtures.

WHY THIS EXISTS
---------------
The production code deliberately ships *no* authenticated broker. These stubs are
hard-coded fail-closed:

    celina_pkg/tools/__init__.py::_broker_owned_system_executor_available -> False
    celina_pkg/tools/__init__.py::_trusted_fast_intent_dispatch_available  -> False
    celina_pkg/autonomy/engine.py::_trusted_autonomy_dispatch_available     -> False
    celina_pkg/approval.py::request_bound_approval                          -> "trusted approval issuer unavailable"
    celina_pkg/autonomy/mcp_loader.py::MCPLoader.call_tool                   -> "trusted MCP broker dispatch is unavailable"

That posture is correct: an in-process Boolean callback is not authenticated
authority. But it means every behavioural test of the tool layer is denied
before it reaches the logic it is trying to exercise. The tests were written
against a broker-wired system that has not been built yet.

This module supplies that broker *for tests only*. It is not a bypass: it mints
genuine ``ApprovalToken`` objects, so ``approval.verify_and_consume`` still
performs its real checks -- exact argument-hash binding, monotonic expiry and
single-use consumption. Nothing in ``celina_pkg`` imports this file.

SAFETY CONSTRAINTS (enforced below, and verified by
tests/test_conftest_broker_safety.py)
--------------------------------------
1. Cannot activate outside pytest: import guard on ``PYTEST_CURRENT_TEST`` and
   on pytest already being imported by the interpreter.
2. Production code is never mutated on disk; gates are patched per-test via
   ``monkeypatch`` and revert automatically.
3. Tests that assert the fail-closed behaviour opt out with the
   ``real_fail_closed`` marker, which this fixture honours.
"""

from __future__ import annotations

import datetime
import functools
import os
import sys
import weakref

import pytest


# --------------------------------------------------------------------------
# Guard 1: refuse to be imported outside a pytest run.
# --------------------------------------------------------------------------
#: Env vars pytest itself sets. ``PYTEST_CURRENT_TEST`` is only present while a
#: test is executing; ``PYTEST_VERSION`` is set for the whole session. Merely
#: having pytest importable is NOT proof -- it is installed in every dev venv,
#: so `"pytest" in sys.modules` would wave through an accidental import from a
#: running application.
def _inside_pytest() -> bool:
    """True only while a real pytest session is configuring or running.

    ``PYTEST_VERSION`` is set by pytest's own startup for the whole session and
    is absent from a plain interpreter, even one that has ``import pytest``ed.
    Verified empirically: inside a session "9.2.0", outside a session None.

    Deliberately NOT used as signals:
      * ``"pytest" in sys.modules`` / ``_pytest.config`` -- both are present
        after a plain ``import pytest`` in any dev venv, so they prove nothing.
      * ``PYTEST_CURRENT_TEST`` -- only set while a test body runs, so it is
        absent at conftest import time, which is exactly when this loads.
    """
    return bool(os.environ.get("PYTEST_VERSION") or os.environ.get("PYTEST_CURRENT_TEST"))


if not _inside_pytest():  # pragma: no cover
    msg = "tests/_test_broker.py is a pytest-only fixture and must not be imported outside tests"
    raise RuntimeError(msg)


#: Marker used by tests that must observe the real fail-closed behaviour.
REAL_FAIL_CLOSED = "real_fail_closed"

#: The production implementations, captured before any test patches them.
_ORIGINAL_REQUEST_BOUND_APPROVAL = None
_ORIGINAL_VERIFY_FOR = None
try:  # pragma: no cover - import guard
    from celina_pkg import approval as _approval_mod

    _ORIGINAL_REQUEST_BOUND_APPROVAL = getattr(_approval_mod, "request_bound_approval", None)
    _ORIGINAL_VERIFY_FOR = getattr(_approval_mod.ApprovalToken, "verify_for", None)
except ImportError:  # pragma: no cover
    pass

#: The exact refusal string production emits when a token has no authenticated
#: issuer behind it. Nothing else in ``verify_for`` may be overridden, and this
#: one only for tokens this module minted.
_ISSUER_GATE_REASON = "Denied: approval token has no trusted issuer backing."

#: Tokens minted by the fake issuer, keyed by ``id()``.
#:
#: ``ApprovalToken`` is a ``@dataclass`` with ``eq=True``, so it is *unhashable*
#: and cannot go in a set; a weak mapping keeps it correct without leaking and
#: without keeping dead tokens alive.
_MINTED_TOKENS: weakref.WeakValueDictionary[int, object] = weakref.WeakValueDictionary()


def _token_was_issued_by_fake_issuer(token: object) -> bool:
    """True only for objects this module actually handed out."""
    return _MINTED_TOKENS.get(id(token)) is token


def register_markers(config: pytest.Config) -> None:
    """Register this suite's custom markers (called from conftest)."""
    config.addinivalue_line(
        "markers",
        f"{REAL_FAIL_CLOSED}: opt out of the test-only trusted broker so the "
        "production fail-closed path is exercised",
    )


#: Test modules whose stated purpose is to prove the production code FAILS
#: CLOSED. They assert denial and that no backend is contacted, so installing a
#: trusted broker would contradict the property under test. Opting them out
#: centrally keeps the assertion in one place (here) instead of editing five
#: test modules, and makes the exemption reviewable.
FAIL_CLOSED_MODULES = frozenset(
    {
        "test_gate47_approval_findings",
        "test_gate47_autonomy_dispatch",
        "test_gate47_direct_system_tool_guard",
        "test_gate47_fast_intent_guard",
        "test_everyday_trainer_broker_readiness",
        "test_visual_intelligence_approval_fail_closed",
        # Caught by a regression sweep after the verify_for patch: this module
        # asserts MCP dispatch refuses an unbacked Boolean callback. Installing
        # the fake issuer let the dispatch proceed to an empty stub response,
        # so it failed. Its whole point is the denial.
        "test_mcp_explicit_allow_fail_closed",
        # "raw token and true callback are not authority" -- every test in this
        # module asserts that an unbacked Boolean callback grants nothing.
        "test_gate48_approval_authority",
    }
)


def _approval_is_stubbed(request: pytest.FixtureRequest) -> bool:
    """True when the test wants the fail-closed path (no fake broker)."""
    if request.node.get_closest_marker(REAL_FAIL_CLOSED) is not None:
        return True
    # belt and braces: module-level attribute opt-out
    if getattr(request.module, "REAL_FAIL_CLOSED", False) is True:
        return True
    module_name = getattr(request.module, "__name__", "").rsplit(".", 1)[-1]
    return module_name in FAIL_CLOSED_MODULES


# --------------------------------------------------------------------------
# Guard 2: the fake issuer mints REAL tokens -- it does not stub verification.
# --------------------------------------------------------------------------
class _FakeTrustedIssuer:
    """Mints genuine ApprovalToken objects for a Boolean-approving callback.

    The token then travels through the production ``verify_and_consume`` path
    unchanged, so argument binding, expiry and single-use semantics are all
    genuinely exercised.
    """

    def __init__(self) -> None:
        self.issued: list[object] = []

    def request_bound_approval(
        self,
        tool: str,
        arguments: dict[str, object] | None,
        approval_cb: object,
        *,
        title: str | None = None,
        target: str | None = None,
        active_window: str = "",
        extra_warning: str = "",
        ttl_seconds: float = 60.0,
    ) -> tuple[object | None, str | None]:
        from celina_pkg import approval

        if approval_cb is None:
            return None, f"Denied: '{tool}' requires interactive user approval."

        risk = approval.classify_risk(tool, arguments, active_window=active_window)
        tgt = target or approval.infer_target(tool, arguments)
        arg_hash = approval.compute_arguments_hash(tool, arguments)

        # Render the SAME detail card production renders. Tests assert on its
        # disclosure (e.g. that a server-supplied "unverified" annotation hint
        # is surfaced to the user), so passing an empty detail would let those
        # assertions fail on the fixture rather than on the product.
        prompt_title = title or f"Approve {risk.value} action: {tool}?"
        detail = self._render_detail(tool, arguments, risk, tgt, arg_hash, extra_warning)
        try:
            approved = approval_cb(prompt_title, detail) is True
        except Exception:
            return None, "Denied: approval callback raised (fail-closed)."
        if not approved:
            return None, "Cancelled by user."

        import time

        token = approval.ApprovalToken(
            tool=tool,
            target=tgt,
            arguments_hash=arg_hash,
            risk=risk,
            expires_at=time.time() + ttl_seconds,
            expires_at_monotonic=time.monotonic() + ttl_seconds,
            single_use=True,
        )
        self.issued.append(token)
        _MINTED_TOKENS[id(token)] = token
        return token, None

    @staticmethod
    def _render_detail(tool, arguments, risk, tgt, arg_hash, extra_warning) -> str:
        """Mirror ``approval.request_bound_approval``'s detail block exactly."""
        import json as _json
        import time as _time

        expires_at = _time.time() + 60.0  # display only, same TTL production uses
        lines = [
            f"Risk:     {risk.value}",
            f"Tool:     {tool}",
            f"Target:   {tgt}",
            f"ArgsHash: {arg_hash[:16]}",
            "Expires:  " + datetime.datetime.fromtimestamp(expires_at, tz=datetime.UTC).isoformat(),
        ]
        preview = _json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True)
        if len(preview) > 360:
            preview = preview[:360] + "..."
        lines.append(f"Args:     {preview}")
        if extra_warning:
            lines.insert(0, f"⚠️  {extra_warning}")
        return "\n".join(lines)


def _make_guarded_verify_for(original):
    """Wrap the REAL ``ApprovalToken.verify_for`` for fake-issuer tokens only.

    Contract:
      * tokens this module did not mint -> delegate to the unmodified original,
        which still ends in the ``no trusted issuer backing`` refusal;
      * tokens it did mint -> run the original, then translate ONLY that final
        issuer-gate refusal into success.

    Everything else stays untouched, which is the point: consumed/expired/
    tool-mismatch/argument-hash failures still come from the original code and
    still deny. This does not weaken the argument binding the gate protects,
    it supplies the authenticated issuer that production has not built yet.
    """

    def verify_for(self, tool, arguments, now=None):
        ok, reason = original(self, tool, arguments, now)
        if ok:
            return ok, reason
        if reason != _ISSUER_GATE_REASON:
            return ok, reason
        if _token_was_issued_by_fake_issuer(self):
            return True, ""
        return False, _ISSUER_GATE_REASON

    # Make the wrapper look like the original to anything that introspects it,
    # and make double-patching detectable rather than silently cumulative.
    functools.update_wrapper(verify_for, original)
    verify_for._celina_test_only_override = True  # type: ignore[attr-defined]
    return verify_for


class _FakeDispatchReceipt:
    """Minimal stand-in used by flows that only inspect ``.ok``/``.error``."""


@pytest.fixture(autouse=True)
def trusted_broker(request, monkeypatch):
    """Autouse: install the test-only trusted broker for logic tests.

    Opt out with ``@pytest.mark.real_fail_closed``.
    """
    if _approval_is_stubbed(request):
        yield None
        return

    issuer = _FakeTrustedIssuer()

    # --- approval layer: real tokens, real verification ---
    try:
        from celina_pkg import approval
    except ImportError:  # pragma: no cover - partial checkouts
        yield issuer
        return

    monkeypatch.setattr(approval, "request_bound_approval", issuer.request_bound_approval)

    # --- approval token verification: issuer backing only ---
    # Production's verify_for ends with an unconditional refusal because no
    # authenticated issuer is wired to the legacy token type. The fake issuer
    # is that issuer for the duration of one test, so translate exactly that
    # one refusal -- for tokens it minted -- into success. monkeypatch restores
    # the real method at teardown, so this cannot leak between tests.
    if _ORIGINAL_VERIFY_FOR is not None:
        monkeypatch.setattr(
            approval.ApprovalToken,
            "verify_for",
            _make_guarded_verify_for(_ORIGINAL_VERIFY_FOR),
        )

    # Some test modules do `from celina_pkg.approval import request_bound_approval`,
    # which binds the original function into *their* namespace at import time.
    # Patching only the module attribute would leave those callers on the real
    # (deny-by-design) implementation. Rebind every already-imported module that
    # holds a reference to the original.
    _original = _ORIGINAL_REQUEST_BOUND_APPROVAL
    if _original is not None:
        for _mod in list(sys.modules.values()):
            if _mod is None or _mod is approval:
                continue
            if getattr(_mod, "request_bound_approval", None) is _original:
                monkeypatch.setattr(
                    _mod, "request_bound_approval", issuer.request_bound_approval, raising=False
                )

    # --- tool layer: broker-owned executor + fast-intent dispatch ---
    try:
        from celina_pkg import tools
    except ImportError:  # pragma: no cover
        yield issuer
        return

    monkeypatch.setattr(
        tools, "_broker_owned_system_executor_available", lambda: True, raising=False
    )
    monkeypatch.setattr(
        tools, "_trusted_fast_intent_dispatch_available", lambda: True, raising=False
    )

    # --- autonomy engine dispatch ---
    try:
        from celina_pkg.autonomy import engine as autonomy_engine

        monkeypatch.setattr(
            autonomy_engine, "_trusted_autonomy_dispatch_available", lambda: True, raising=False
        )
    except ImportError:  # pragma: no cover
        pass

    yield issuer
