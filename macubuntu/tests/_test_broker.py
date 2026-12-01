"""Scoped, pytest-only approval issuer and broker-gate fixture for logic/coverage tests.

Production code in ``celina_pkg`` fails closed when no authenticated approval
broker is wired.  This helper provides a strictly scoped, in-memory test-only
issuer and executor-gate override for non-security-boundary unit tests so they
can exercise tool/connector/wiring logic without weakening production code or
security-boundary tests.

Safety invariants:
  1. Refuses to activate unless ``PYTEST_CURRENT_TEST`` is set in ``os.environ``.
  2. Applied ONLY to an explicit allowlist of non-security-boundary test files;
     all fail-closed security tests (Gate 4.7, AI OS boundaries, strict sandbox,
     CLI bridge guards, etc.) remain completely unpatched by default.
  3. Still enforces callback presence, callback denial/exception fail-closed,
     exact tool + SHA-256 argument hash binding, monotonic expiry, single-use
     atomicity, and minted-token provenance (unminted/forged tokens fail closed).
  4. Never patches ``cli_bridge._trusted_cli_dispatch_available`` (real argv
     dispatch must remain disabled).
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import time
import weakref
from typing import Any

# Non-CLI broker-owned executor gates.
# NOTE: celina_pkg.cli_bridge._trusted_cli_dispatch_available is intentionally
# omitted: a test-only issuer cannot make raw argv execution safe.
BROKER_EXECUTOR_GATES: tuple[tuple[str, str], ...] = (
    ("celina_pkg.tools", "_broker_owned_system_executor_available"),
    ("celina_pkg.tools", "_trusted_fast_intent_dispatch_available"),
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
)

# Explicit allowlist of non-security-boundary test modules (relative to tests/)
# that exercise logic/coverage behind the approval issuer or broker gates.
# Fail-closed security boundary tests are NEVER listed here.
SCOPED_NON_SECURITY_TEST_MODULES: frozenset[str] = frozenset(
    {
        "acceptance/test_prompt_injection_e2e.py",
        "audit/unit/test_approval_concurrency.py",
        "audit/unit/test_approval_coverage.py",
        "audit/unit/test_connector_base_coverage.py",
        "audit/unit/test_tools_coverage.py",
        "audit/unit/test_tools_coverage_2.py",
        "audit/unit/test_tools_coverage_3.py",
        "audit/unit/test_tools_coverage_4.py",
        "audit/unit/test_tools_coverage_5.py",
        "audit/unit/test_tools_coverage_7.py",
        "audit/unit/test_tools_coverage_8.py",
        "audit/unit/test_tools_coverage_9.py",
        "audit/unit/test_tools_coverage_11.py",
        "audit/unit/test_tools_coverage_15.py",
        "audit/unit/test_tools_coverage_16.py",
        "audit/unit/test_tools_coverage_22.py",
        "audit/unit/test_tools_coverage_23.py",
        "audit/unit/test_tools_coverage_24.py",
        "audit/unit/test_tools_coverage_27.py",
        "audit/unit/test_tools_coverage_29.py",
        "audit/unit/test_tools_file_ops_coverage.py",
        "selfimprove/test_gate45_layer_coverage.py",
        "selfimprove/test_gate45_workspace.py",
        "selfimprove/test_wiring_approval.py",
        "selfimprove/test_wiring_token_store_edges.py",
        "test_artemis_bridge.py",
        "test_gate46_tools_backbone.py",
        "test_libreoffice_uno.py",
        "test_mcp_loader.py",
        "test_operational_trust.py",
        "test_skills_sandbox_gui_appnap.py",
    }
)


def _assert_inside_pytest() -> None:
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("Test-only broker issuer cannot be activated outside pytest.")


class TestOnlyApprovalIssuer:
    """In-memory, pytest-only approval token issuer with provenance tracking."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._minted_ids: set[int] = set()

    def register(self, token: Any) -> None:
        _assert_inside_pytest()
        token_id = id(token)
        with self._lock:
            self._minted_ids.add(token_id)

        def _cleanup(tid: int = token_id) -> None:
            with self._lock:
                self._minted_ids.discard(tid)

        weakref.finalize(token, _cleanup)

    def is_minted(self, token: Any) -> bool:
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        with self._lock:
            return id(token) in self._minted_ids


def install_test_broker(monkeypatch: Any) -> TestOnlyApprovalIssuer:
    """Install the pytest-only approval issuer and non-CLI broker gates."""
    _assert_inside_pytest()

    from celina_pkg import approval
    from celina_pkg.connectors import base as connector_base

    issuer = TestOnlyApprovalIssuer()

    def _request_bound_approval(
        tool: str,
        arguments: dict[str, Any] | None,
        approval_cb: approval.ApprovalCallback | None,
        *,
        title: str | None = None,
        target: str | None = None,
        active_window: str = "",
        extra_warning: str = "",
        ttl_seconds: float = 60.0,
    ) -> tuple[approval.ApprovalToken | None, str | None]:
        _assert_inside_pytest()
        if approval_cb is None:
            return None, f"Denied: '{tool}' requires interactive user approval."

        risk = approval.classify_risk(tool, arguments, active_window=active_window)
        tgt = target or approval.infer_target(tool, arguments)
        arg_hash = approval.compute_arguments_hash(tool, arguments)
        ttl = max(5.0, min(300.0, float(ttl_seconds)))
        expires_at = time.time() + ttl
        expires_at_monotonic = time.monotonic() + ttl

        token = approval.ApprovalToken(
            tool=tool,
            target=tgt,
            arguments_hash=arg_hash,
            risk=risk,
            expires_at=expires_at,
            expires_at_monotonic=expires_at_monotonic,
            single_use=True,
        )

        record = token.to_record()
        args_preview = json.dumps(arguments or {}, ensure_ascii=False, sort_keys=True)
        if len(args_preview) > 360:
            args_preview = args_preview[:360] + "..."

        detail_lines = [
            f"Risk:     {record['risk']}",
            f"Tool:     {record['tool']}",
            f"Target:   {record['target']}",
            f"ArgsHash: {record['arguments_hash'][:16]}",
            f"Expires:  {record['expires_at']}",
            f"Args:     {args_preview}",
        ]
        if extra_warning:
            detail_lines.insert(0, f"⚠️  {extra_warning}")

        prompt_title = title or f"Approve {risk.value} action: {tool}?"
        try:
            approved = bool(approval_cb(prompt_title, "\n".join(detail_lines)))
        except Exception:
            return None, "Denied: approval callback raised (fail-closed)."
        if not approved:
            return None, "Cancelled by user."

        issuer.register(token)
        return token, None

    def _verify_for(
        self: approval.ApprovalToken,
        tool: str,
        arguments: dict[str, Any] | None,
        now: float | None = None,
    ) -> tuple[bool, str]:
        ts = time.monotonic() if now is None else now
        if self.single_use and self.consumed:
            return False, "Approval token already consumed; fresh confirmation required."
        if ts > self.expires_at_monotonic:
            return False, "Approval token expired; fresh confirmation required."
        if tool != self.tool:
            return False, f"Approval tool mismatch (approved '{self.tool}', attempted '{tool}')."
        actual_hash = approval.compute_arguments_hash(tool, arguments)
        if actual_hash != self.arguments_hash:
            return False, (
                "Approval arguments changed after confirmation "
                f"(approved {self.arguments_hash[:12]} != actual {actual_hash[:12]})."
            )
        if not issuer.is_minted(self):
            return False, "Denied: approval token has no trusted issuer backing."
        return True, ""

    def _gate_request_approval(
        self: connector_base.AllowDenyGate,
        action_name: str,
        connector_name: str,
        risk_level: approval.RiskLevel,
        params: dict[str, Any],
    ) -> bool:
        _assert_inside_pytest()
        if not self.requires_approval(risk_level):
            return True
        if self._approval_cb is None:
            return False
        try:
            return bool(
                self._approval_cb(
                    f"Approve {connector_name}.{action_name} ({risk_level.value})?",
                    json.dumps(params or {}, sort_keys=True, default=str)[:360],
                )
            )
        except Exception:
            return False

    def _gate_resolve_pending(
        self: connector_base.AllowDenyGate,
        action_id: str,
        approved: bool,
    ) -> dict[str, Any] | None:
        _assert_inside_pytest()
        entry = self._pending.pop(action_id, None)
        if not approved or entry is None:
            return None
        return entry.get("action")

    def _approval_engine_request_sync(
        self: approval.ApprovalEngine,
        *,
        tool: str,
        arguments_hash: str,
        context: str,
        timeout: int = 300,
    ) -> bool:
        _assert_inside_pytest()
        if not tool or not arguments_hash or self._approval_cb is None:
            return False
        risk = approval.TOOL_RISK_MAP.get(tool, approval.RiskLevel.SECURITY_SENSITIVE)
        ttl = max(5.0, min(300.0, float(timeout)))
        token = approval.ApprovalToken(
            tool=tool,
            target=f"autonomy:{tool}",
            arguments_hash=arguments_hash,
            risk=risk,
            expires_at=time.time() + ttl,
            expires_at_monotonic=time.monotonic() + ttl,
            single_use=True,
        )
        self._pending[arguments_hash] = token
        title = f"Autonomy approval ({risk.value}): {tool}"
        details = (
            f"Tool:     {tool}\n"
            f"Risk:     {risk.value}\n"
            f"ArgsHash: {arguments_hash[:16]}\n"
            f"Timeout:  {int(timeout)}s\n"
            f"Goal:     {context[:280]}"
        )
        try:
            approved = bool(self._approval_cb(title, details))
        except Exception:
            self._pending.pop(arguments_hash, None)
            return False
        stored = self._pending.pop(arguments_hash, None)
        if not approved or stored is None or stored.arguments_hash != arguments_hash:
            return False
        issuer.register(stored)
        return True

    orig_request = approval.request_bound_approval
    monkeypatch.setattr(approval, "request_bound_approval", _request_bound_approval)
    # Rebind modules that imported `from celina_pkg.approval import request_bound_approval`.
    for mod in list(sys.modules.values()):
        if mod is None or mod is approval:
            continue
        if getattr(mod, "request_bound_approval", None) is orig_request:
            monkeypatch.setattr(mod, "request_bound_approval", _request_bound_approval)

    monkeypatch.setattr(approval.ApprovalToken, "verify_for", _verify_for)
    monkeypatch.setattr(approval.ApprovalEngine, "request_sync", _approval_engine_request_sync)
    monkeypatch.setattr(connector_base.AllowDenyGate, "request_approval", _gate_request_approval)
    monkeypatch.setattr(connector_base.AllowDenyGate, "resolve_pending", _gate_resolve_pending)

    for mod_name, attr_name in BROKER_EXECUTOR_GATES:
        mod = importlib.import_module(mod_name)
        if hasattr(mod, attr_name):
            monkeypatch.setattr(mod, attr_name, lambda: True)

    return issuer
