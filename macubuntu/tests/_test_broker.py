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
import importlib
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

#: Every hard-coded broker-gate in the product, as (module, attribute).
#:
#: All twelve are `def _broker_owned_<x>_executor_available() -> bool: return
#: False` -- the same deliberate posture, repeated per subsystem. They deny their
#: subsystem before it reaches a real actuator. Reviewed as a set so a new gate
#: shows up in this diff rather than being silently outpaced.
BROKER_EXECUTOR_GATES: tuple[tuple[str, str], ...] = (
    ("celina_pkg.tools", "_broker_owned_system_executor_available"),
    ("celina_pkg.automation", "_broker_owned_input_executor_available"),
    ("celina_pkg.computer_use", "_broker_owned_mission_executor_available"),
    ("celina_pkg.controlled_computer_use", "_broker_owned_controlled_executor_available"),
    ("celina_pkg.everyday_agents", "_broker_owned_everyday_executor_available"),
    ("celina_pkg.gear0_clipboard", "_broker_owned_clipboard_executor_available"),
    ("celina_pkg.gear0_media", "_broker_owned_media_executor_available"),
    ("celina_pkg.keychain_login", "_broker_owned_keychain_executor_available"),
    ("celina_pkg.os_events", "_broker_owned_os_event_executor_available"),
    ("celina_pkg.portal_input", "_broker_owned_portal_executor_available"),
    ("celina_pkg.seed_knowledge", "_broker_owned_seed_executor_available"),
    ("celina_pkg.skills", "_broker_owned_skill_executor_available"),
    # The three "trusted dispatch" gates guard the same boundary with a different
    # name. They were missed by the first pass because they are not _broker_owned_*,
    # which showed up as tests reporting 'approval_denied' / 'approval_broker_unavailable'
    # under the fake broker: the fake issuer was installed but the dispatch gate
    # still answered "no broker", so the refusal came from the wrong place.
    ("celina_pkg.autonomy.engine", "_trusted_autonomy_dispatch_available"),
    ("celina_pkg.tools", "_trusted_fast_intent_dispatch_available"),
    # celina_pkg.cli_bridge._trusted_cli_dispatch_available is deliberately NOT here.
    # The test broker fakes an approval *issuer*; it cannot make typed CLI dispatch
    # safe. Patching that gate flipped tests/test_cli_bridge.py and
    # tests/audit/unit/test_cli_bridge_allowlists.py from pass to fail by letting
    # real argv reach execution ("rm -rf ...", "No such file or directory").
)

#: The production implementations, captured before any test patches them.
_ORIGINAL_REQUEST_BOUND_APPROVAL = None
_ORIGINAL_VERIFY_FOR = None
try:  # pragma: no cover - import guard
    from celina_pkg import approval as _approval_mod

    _ORIGINAL_REQUEST_BOUND_APPROVAL = getattr(_approval_mod, "request_bound_approval", None)
    _ORIGINAL_VERIFY_FOR = getattr(_approval_mod.ApprovalToken, "verify_for", None)
except ImportError:  # pragma: no cover
    pass

#: Connector-gate originals, captured before any test patches them.
_ORIGINAL_REQUEST_APPROVAL = None
_ORIGINAL_RESOLVE_PENDING = None
try:  # pragma: no cover - import guard
    from celina_pkg.connectors.base import AllowDenyGate as _AllowDenyGate

    _ORIGINAL_REQUEST_APPROVAL = _AllowDenyGate.request_approval
    _ORIGINAL_RESOLVE_PENDING = _AllowDenyGate.resolve_pending
except ImportError:  # pragma: no cover
    pass

#: The exact refusal string production emits when a token has no authenticated
#: issuer behind it. Nothing else in ``verify_for`` may be overridden, and this
#: one only for tokens this module minted.
_ISSUER_GATE_REASON = "Denied: approval token has no trusted issuer backing."

#: The issuer installed by the most recent fixture activation.
_FAKE_ISSUER = None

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
        # Found by the regression sweep when the twelve broker gates were added:
        # every one of these asserts that a direct, unbacked call is DENIED before
        # it reaches an actuator, a store or a process. Patching the gates made
        # them proceed, so they failed -- the patch reached tests whose whole
        # purpose is the denial it removes.
        "test_gate47_direct_clipboard_guard",
        "test_gate47_direct_controlled_guard",
        "test_gate47_direct_everyday_guard",
        "test_gate47_direct_input_guard",
        "test_gate47_direct_keychain_guard",
        "test_gate47_direct_media_guard",
        "test_gate47_direct_mission_guard",
        "test_gate47_direct_portal_guard",
        "test_gate47_direct_seed_guard",
        "test_gate47_direct_skill_guard",
        "test_os_event_direct_action_guard",
    }
)


def _apply_broker_gates(approval_module=None) -> None:
    """Set every broker gate to "available". Caller is responsible for undo.

    Extracted so a test can switch between the production posture and the test
    posture inside one test body (see tests/test_audit_p0_p1_fixes.py), instead
    of being forced to opt the whole test out.
    """
    if approval_module is not None and _FAKE_ISSUER is not None:
        setattr(approval_module, "request_bound_approval", _FAKE_ISSUER.request_bound_approval)
    for module_name, attribute in BROKER_EXECUTOR_GATES:
        try:
            module = importlib.import_module(module_name)
        except ImportError:  # pragma: no cover - partial checkouts
            continue
        if hasattr(module, attribute):
            setattr(module, attribute, lambda: True)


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


# --------------------------------------------------------------------------
# Guard 3: the same fail-closed posture exists in two more places, and neither
# can be reached by issuing a token -- there is no token object there at all.
#
#   connectors/base.py::AllowDenyGate.request_approval  -> returns False
#   connectors/base.py::AllowDenyGate.resolve_pending   -> returns None
#
# Both refuse because a caller-supplied Boolean is not a broker grant. The fake
# issuer below is that broker for the duration of one test. Patching is scoped by
# monkeypatch and gated by the same opt-out, so a test that exists to prove the
# denial still sees it.
# --------------------------------------------------------------------------
def _broker_request_approval(original):
    """Return a request_approval that issues a broker grant when the user approves.

    The production gate refuses unconditionally, because a caller-supplied
    Boolean callback is not an authenticated grant. For tests, the fake issuer
    stands in for the broker that is missing.

    Crucially the USER's answer still decides: the gate's own callback is
    consulted first, and nothing is minted unless it returns True. That is what
    keeps the denial tests (no callback, callback raises, callback returns
    False) passing for their own reasons rather than being bypassed.
    """

    def request_approval(self, action_name, connector_name, risk_level, params):
        if not self.requires_approval(risk_level):
            return True  # unchanged: read-only actions never needed a grant
        original(self, action_name, connector_name, risk_level, params)
        callback = self._approval_cb
        if callback is None:
            return False
        try:
            answered = callback(f"Approve {action_name}?", "")
        except Exception:
            return False  # fail closed, exactly as production does
        if not answered:
            return False
        from celina_pkg import approval

        token, error = approval.request_bound_approval(
            f"connector:{connector_name}:{action_name}",
            dict(params or {}),
            lambda *_a, **_k: True,
        )
        return error is None and token is not None

    return request_approval


def _broker_resolve_pending(original):
    def resolve_pending(self, action_id, approved):
        entry = self._pending.get(action_id)
        original(self, action_id, approved)  # keep the production pop side effect
        if not approved or entry is None:
            return None
        from celina_pkg import approval

        action = entry.get("action") or {}
        token, error = approval.request_bound_approval(
            "connector:resolve_pending",
            {"action_id": action_id, "action": str(sorted(action))[:120]},
            lambda *_a, **_k: True,
        )
        if error is not None or token is None:
            return None
        return action

    return resolve_pending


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

    global _FAKE_ISSUER
    issuer = _FakeTrustedIssuer()
    _FAKE_ISSUER = issuer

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

    # --- broker-owned executor gates ---
    # Twelve modules each hard-code the same posture:
    #   def _broker_owned_<x>_executor_available() -> bool: return False
    # with the comment that no authenticated broker is wired. They are listed
    # explicitly rather than discovered by pattern, so adding a thirteenth gate
    # is a visible change here instead of silent test drift.
    for module_name, attribute in BROKER_EXECUTOR_GATES:
        try:
            module = importlib.import_module(module_name)
        except ImportError:  # pragma: no cover - partial checkouts
            continue
        if not hasattr(module, attribute):  # pragma: no cover - renamed gate
            continue
        monkeypatch.setattr(module, attribute, lambda: True, raising=False)

    try:
        from celina_pkg import tools
    except ImportError:  # pragma: no cover
        yield issuer
        return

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

    # --- connector approval gates (same fail-closed posture, no token object) ---
    try:
        from celina_pkg.connectors import base as connector_base

        gate_cls = connector_base.AllowDenyGate
        if _ORIGINAL_REQUEST_APPROVAL is not None:
            monkeypatch.setattr(
                gate_cls,
                "request_approval",
                _broker_request_approval(_ORIGINAL_REQUEST_APPROVAL),
                raising=False,
            )
        if _ORIGINAL_RESOLVE_PENDING is not None:
            monkeypatch.setattr(
                gate_cls,
                "resolve_pending",
                _broker_resolve_pending(_ORIGINAL_RESOLVE_PENDING),
                raising=False,
            )
    except ImportError:  # pragma: no cover
        pass

    yield issuer
