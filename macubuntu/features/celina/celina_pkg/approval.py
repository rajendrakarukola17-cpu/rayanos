"""Celina AI (Celly) - Risk-Aware, Argument-Bound Approval System (Phase 4)
Replaces coarse boolean approval with cryptographic argument binding:
  - 8 explicit RiskLevel tiers
  - ApprovalToken binding (tool, target, canonical SHA-256 arguments_hash, risk, expires_at)
  - Exact final-argument verification immediately before execution
  - Mandatory fresh per-step re-confirmation for high-risk actions (NEVER bypassed by
    upfront skill approval!)
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

log = logging.getLogger(__name__)

ApprovalCallback = Callable[[str, str], bool]


def _trusted_issuer_available() -> bool:
    """Report whether an authenticated broker approval issuer is wired.

    A Boolean callback is never proof of an authoritative grant, so this stays
    False until a trusted issuer integration is independently verified. Tests
    that exercise the legacy in-process flow monkeypatch this seam.
    """
    return False


_ISSUER_KEY: bytes | None = None
_ISSUER_KEY_SOURCE: str | None = None
_ISSUER_KEY_LOCK = threading.Lock()

_BROKER_MODE_ENV = "CELINA_APPROVAL_BROKER_MODE"
_ISSUER_KEY_ENV = "CELINA_APPROVAL_ISSUER_KEY"


def approval_broker_available() -> bool:
    """Whether the trusted approval broker is up and usable for Tier-2 tools.

    Tier-2 execution is broker-mandatory: when the broker is down or disabled
    this returns False and Tier-2 calls deny. No broker client is wired into
    this process yet, so this stays False; a verified broker integration is
    the only thing that may flip it (tests monkeypatch this seam).
    """
    return False


def broker_mode_enabled() -> bool:
    """True when the trusted launcher has enabled the out-of-process broker.

    In broker mode the broker daemon is the ONLY holder of the issuer key:
    this (assistant) process must neither mint nor verify legacy
    ApprovalTokens — it requests one-use grants over the broker's command
    socket instead. The launcher sets CELINA_APPROVAL_BROKER_MODE=1 in the
    assistant's environment and deliberately does NOT give it the issuer key.
    """
    return os.environ.get(_BROKER_MODE_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _issuer_key() -> bytes | None:
    """Returns the approval-issuer HMAC key, or None when this process must
    not hold one (issue #41 follow-up).

    Key custody rules:
    * Broker mode (assistant process): ALWAYS None — even if
      CELINA_APPROVAL_ISSUER_KEY is somehow present in this process's
      environment, it is ignored here; only the broker daemon holds the key,
      so nothing this process mints can verify.
    * Broker disabled (legacy/test mode): the key is read from
      CELINA_APPROVAL_ISSUER_KEY when provisioned; otherwise a per-process
      random key is generated so the test/simulated issuer can mint and
      verify within one process. This provides NO production protection by
      itself: with the broker disabled, _trusted_issuer_available() is False
      and every bound approval is denied regardless of signatures.
    """
    global _ISSUER_KEY, _ISSUER_KEY_SOURCE
    if broker_mode_enabled():
        return None
    raw = os.environ.get(_ISSUER_KEY_ENV, "")
    source = f"env:{raw}" if raw else "process-random"
    if _ISSUER_KEY is None or _ISSUER_KEY_SOURCE != source:
        with _ISSUER_KEY_LOCK:
            if _ISSUER_KEY is None or _ISSUER_KEY_SOURCE != source:
                if raw:
                    try:
                        _ISSUER_KEY = bytes.fromhex(raw)
                    except ValueError:
                        _ISSUER_KEY = raw.encode("utf-8")
                else:
                    _ISSUER_KEY = secrets.token_bytes(32)
                _ISSUER_KEY_SOURCE = source
    return _ISSUER_KEY


def _token_signature(
    tool: str, target: str, arguments_hash: str, risk: "RiskLevel", expires_at_monotonic: float
) -> str:
    canonical = json.dumps(
        {
            "tool": tool,
            "target": target,
            "arguments_hash": arguments_hash,
            "risk": risk.value,
            "expires_at_monotonic": repr(float(expires_at_monotonic)),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    key = _issuer_key()
    if key is None:
        return ""
    return hmac.new(key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def mint_approval_token(
    tool: str,
    arguments: dict[str, Any] | None = None,
    *,
    target: str = "",
    risk: "RiskLevel | None" = None,
    ttl_seconds: float = 120.0,
    arguments_hash: str | None = None,
) -> "ApprovalToken":
    """Mints an issuer-signed ApprovalToken. This is the ONLY path that
    produces a token `verify_and_consume` will accept (when an issuer is
    wired); direct ApprovalToken construction is unsigned and rejected.

    In broker mode this process holds no issuer key, so the returned token
    is unsigned and can never verify — minting is broker-only; callers must
    use broker grants instead. See broker_mode_enabled().
    """
    ttl = max(5.0, min(300.0, float(ttl_seconds)))
    exp_mono = time.monotonic() + ttl
    resolved_risk = risk if risk is not None else classify_risk(tool, arguments)
    resolved_target = target or infer_target(tool, arguments)
    resolved_hash = (
        arguments_hash
        if arguments_hash is not None
        else compute_arguments_hash(tool, arguments)
    )
    return ApprovalToken(
        tool=tool,
        target=resolved_target,
        arguments_hash=resolved_hash,
        risk=resolved_risk,
        expires_at=time.time() + ttl,
        expires_at_monotonic=exp_mono,
        single_use=True,
        issuer_signature=_token_signature(
            tool, resolved_target, resolved_hash, resolved_risk, exp_mono
        ),
    )


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOCAL_MUTATION = "local_mutation"
    DESKTOP_INPUT = "desktop_input"
    FILE_WRITE = "file_write"
    NETWORK_REQUEST = "network_request"
    MESSAGE_SEND = "message_send"
    SHELL_HOST = "shell_host"
    SECURITY_SENSITIVE = "security_sensitive"


# Tools mapped to their exact default risk tier
TOOL_RISK_MAP: dict[str, RiskLevel] = {
    # Read-only
    "get_system_stats": RiskLevel.READ_ONLY,
    "grep_code": RiskLevel.READ_ONLY,
    "list_files": RiskLevel.READ_ONLY,
    "list_running_apps": RiskLevel.READ_ONLY,
    "search_files": RiskLevel.READ_ONLY,
    "search_in_files": RiskLevel.READ_ONLY,
    "read_file": RiskLevel.READ_ONLY,
    "read_function_signatures": RiskLevel.READ_ONLY,
    "read_lines": RiskLevel.READ_ONLY,
    "read_document": RiskLevel.READ_ONLY,
    "get_clipboard": RiskLevel.READ_ONLY,
    "get_highlighted_text": RiskLevel.READ_ONLY,
    "read_screen": RiskLevel.READ_ONLY,
    "find_text_on_screen": RiskLevel.READ_ONLY,
    "inspect_ui_elements": RiskLevel.READ_ONLY,
    "search_memory": RiskLevel.READ_ONLY,
    "cache_status": RiskLevel.READ_ONLY,
    "list_skills": RiskLevel.READ_ONLY,
    "mcp_list_servers": RiskLevel.READ_ONLY,
    "mcp_list_tools": RiskLevel.READ_ONLY,
    "list_quarantined_skills": RiskLevel.READ_ONLY,
    "get_hardware_capabilities": RiskLevel.READ_ONLY,
    "spotlight_query": RiskLevel.READ_ONLY,
    "get_continuity_status": RiskLevel.READ_ONLY,
    "audit_app_permissions": RiskLevel.READ_ONLY,
    "search_active_app_menus": RiskLevel.READ_ONLY,
    "get_upcoming_events": RiskLevel.READ_ONLY,
    "search_contacts": RiskLevel.READ_ONLY,
    "search_browser_bookmarks": RiskLevel.READ_ONLY,
    "prepare_meeting_context": RiskLevel.READ_ONLY,
    "diagnose_systemd_service": RiskLevel.READ_ONLY,
    "get_secret_vault_status": RiskLevel.READ_ONLY,
    # Local state mutations
    "writing_tool_transform": RiskLevel.LOCAL_MUTATION,
    "live_text_ocr": RiskLevel.LOCAL_MUTATION,
    "create_calendar_event": RiskLevel.FILE_WRITE,
    "set_focus_mode": RiskLevel.LOCAL_MUTATION,
    "route_app_audio": RiskLevel.LOCAL_MUTATION,
    "launch_android_mirror": RiskLevel.LOCAL_MUTATION,
    "control_airplay_mirror": RiskLevel.LOCAL_MUTATION,
    "manage_default_apps": RiskLevel.LOCAL_MUTATION,
    "mount_ios_device": RiskLevel.LOCAL_MUTATION,
    "start_ios_continuity_camera": RiskLevel.LOCAL_MUTATION,
    "start_ipad_sidecar_weylus": RiskLevel.LOCAL_MUTATION,
    "respond_ios_notification": RiskLevel.LOCAL_MUTATION,
    "set_volume": RiskLevel.LOCAL_MUTATION,
    "set_brightness": RiskLevel.LOCAL_MUTATION,
    "control_media": RiskLevel.LOCAL_MUTATION,
    "control_connectivity": RiskLevel.LOCAL_MUTATION,
    "open_application": RiskLevel.LOCAL_MUTATION,
    "open_document": RiskLevel.LOCAL_MUTATION,
    "close_application": RiskLevel.LOCAL_MUTATION,
    "toggle_app_nap": RiskLevel.LOCAL_MUTATION,
    "set_clipboard": RiskLevel.LOCAL_MUTATION,
    "set_timer": RiskLevel.LOCAL_MUTATION,
    "remember_fact": RiskLevel.LOCAL_MUTATION,
    "link_knowledge": RiskLevel.LOCAL_MUTATION,
    "manage_goal": RiskLevel.LOCAL_MUTATION,
    "clear_cache": RiskLevel.LOCAL_MUTATION,
    "learn_skill": RiskLevel.LOCAL_MUTATION,
    "save_last_actions_as_skill": RiskLevel.LOCAL_MUTATION,
    "start_recording": RiskLevel.LOCAL_MUTATION,
    "stop_recording": RiskLevel.LOCAL_MUTATION,
    "update_skill": RiskLevel.LOCAL_MUTATION,
    "forget_skill": RiskLevel.LOCAL_MUTATION,
    "save_workspace_snapshot": RiskLevel.LOCAL_MUTATION,
    "set_assistant_identity": RiskLevel.LOCAL_MUTATION,
    # Desktop input
    "click_on_text": RiskLevel.DESKTOP_INPUT,
    "click_position": RiskLevel.DESKTOP_INPUT,
    "scroll_screen": RiskLevel.DESKTOP_INPUT,
    "drag_and_drop": RiskLevel.DESKTOP_INPUT,
    "type_text": RiskLevel.DESKTOP_INPUT,
    "press_hotkey": RiskLevel.DESKTOP_INPUT,
    "autonomous_gui_task": RiskLevel.DESKTOP_INPUT,
    "run_skill": RiskLevel.DESKTOP_INPUT,
    # File writes / moves / deletes
    "write_file": RiskLevel.FILE_WRITE,
    "edit_file": RiskLevel.FILE_WRITE,
    "create_document": RiskLevel.FILE_WRITE,
    "edit_document": RiskLevel.FILE_WRITE,
    "convert_document": RiskLevel.FILE_WRITE,
    "libreoffice_edit": RiskLevel.FILE_WRITE,
    "move_file": RiskLevel.FILE_WRITE,
    "trash_file": RiskLevel.FILE_WRITE,
    # Network requests / external side effects
    "web_search": RiskLevel.NETWORK_REQUEST,
    "fetch_webpage": RiskLevel.NETWORK_REQUEST,
    "fetch_url_text": RiskLevel.NETWORK_REQUEST,
    "get_weather": RiskLevel.NETWORK_REQUEST,
    "get_news_headlines": RiskLevel.NETWORK_REQUEST,
    "get_current_time_zone": RiskLevel.NETWORK_REQUEST,
    "trigger_iot_webhook": RiskLevel.NETWORK_REQUEST,
    "install_community_skill": RiskLevel.NETWORK_REQUEST,
    "mcp_call_tool": RiskLevel.NETWORK_REQUEST,
    # Outbound messaging
    "compose_message": RiskLevel.MESSAGE_SEND,
    # Shell / sandboxed code execution
    "run_shell_command": RiskLevel.SHELL_HOST,
    "run_python_sandbox": RiskLevel.SHELL_HOST,
    "code_sandbox": RiskLevel.SHELL_HOST,
    # Security-sensitive promotions / policy actions / live audio capture
    "transcribe_system_audio": RiskLevel.SECURITY_SENSITIVE,
    "approve_quarantined_skill": RiskLevel.SECURITY_SENSITIVE,
    "reject_quarantined_skill": RiskLevel.LOCAL_MUTATION,
    "submit_goal": RiskLevel.LOCAL_MUTATION,
    # MCP Perception & Actuation (Tier-2 by definition: external MCP processes)
    "computer_click": RiskLevel.DESKTOP_INPUT,
    "computer_type": RiskLevel.DESKTOP_INPUT,
    "vision_ocr": RiskLevel.SECURITY_SENSITIVE,
    "vision_analyze": RiskLevel.SECURITY_SENSITIVE,
    "ghostdesk_click": RiskLevel.DESKTOP_INPUT,
    # Skill management & security scanning
    "ponytail_evaluate": RiskLevel.LOCAL_MUTATION,
    "skilspector_scan": RiskLevel.SECURITY_SENSITIVE,
}

# Sensitive window keywords where typing / synthetic input must ALWAYS re-confirm (or be refused)
_SENSITIVE_WINDOW_HINTS = (
    "terminal",
    "konsole",
    "alacritty",
    "kitty",
    "xterm",
    "tmux",
    "password",
    "keyring",
    "keepass",
    "bitwarden",
    "1password",
    "polkit",
    "authenticate",
    "seahorse",
    "checkout",
    "payment",
)
# Short sensitive tokens matched on word boundaries to avoid false positives like 'databank'/'flashcards'
_SENSITIVE_WINDOW_WORD_RE = re.compile(r"\b(ssh|gpg|bank|sudo)\b", re.IGNORECASE)


def _is_sensitive_window(active_window: str) -> bool:
    win_low = (active_window or "").lower()
    if not win_low:
        return False
    return any(h in win_low for h in _SENSITIVE_WINDOW_HINTS) or bool(
        _SENSITIVE_WINDOW_WORD_RE.search(win_low)
    )


# Tools that ALWAYS require immediate per-action re-confirmation (cannot be bypassed by skill approval)
ALWAYS_RECONFIRM_TOOLS: frozenset[str] = frozenset(
    {
        "run_shell_command",
        "code_sandbox",
        "run_python_sandbox",
        "transcribe_system_audio",
        "compose_message",
        "trigger_iot_webhook",
        "trash_file",
        "move_file",
        "install_community_skill",
        "approve_quarantined_skill",
        "mcp_call_tool",
        "computer_click",
        "computer_type",
        "ghostdesk_click",
        "click_position",
        "drag_and_drop",
        "ponytail_evaluate",
        "skilspector_scan",
    }
)


def _jsonable(value: Any) -> Any:
    """Recursively convert a value to JSON-serializable primitives so
    json.dumps never raises on datetimes, Paths, or other non-standard types.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    # Fallback for datetimes, Paths, enums, custom objects, etc.
    return str(value)


def compute_arguments_hash(tool: str, arguments: dict[str, Any] | None) -> str:
    """Computes a canonical SHA-256 hash bound to the exact tool name and final arguments."""
    payload = {
        "tool": str(tool),
        "arguments": _jsonable(arguments) if isinstance(arguments, dict) else {},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def classify_risk(
    tool: str,
    arguments: dict[str, Any] | None = None,
    active_window: str = "",
) -> RiskLevel:
    """Determines exact effective RiskLevel, escalating for high-risk targets/arguments."""
    base = TOOL_RISK_MAP.get(tool, RiskLevel.SECURITY_SENSITIVE)
    args = arguments or {}

    if tool in {"type_text", "press_hotkey"} and _is_sensitive_window(active_window):
        return RiskLevel.SECURITY_SENSITIVE
    if tool in {"trash_file", "move_file"}:
        return RiskLevel.SECURITY_SENSITIVE
    if tool == "run_shell_command":
        return RiskLevel.SHELL_HOST
    if tool == "mcp_call_tool":
        return RiskLevel.SECURITY_SENSITIVE
    if tool == "trigger_iot_webhook":
        return RiskLevel.NETWORK_REQUEST
    # Escalate any command-like argument trying to install software or touch security settings
    joined = json.dumps(args, ensure_ascii=False).lower()
    if any(
        k in joined
        for k in ("apt install", "dpkg -i", "pip install", "passwd", "sudoers", "visudo", "payment")
    ):
        return RiskLevel.SECURITY_SENSITIVE
    return base


def requires_fresh_confirmation(
    tool: str,
    arguments: dict[str, Any] | None = None,
    active_window: str = "",
) -> bool:
    """Returns True if this action MUST be freshly confirmed immediately prior to execution
    and may NEVER inherit an upfront multi-step workflow/skill approval.
    """
    if tool in ALWAYS_RECONFIRM_TOOLS:
        return True
    risk = classify_risk(tool, arguments, active_window=active_window)
    if risk in {
        RiskLevel.SHELL_HOST,
        RiskLevel.MESSAGE_SEND,
        RiskLevel.SECURITY_SENSITIVE,
    }:
        return True
    if tool in {"type_text", "press_hotkey"} and _is_sensitive_window(active_window):
        return True
    return False


@dataclass
class ApprovalToken:
    tool: str
    target: str
    arguments_hash: str
    risk: RiskLevel
    expires_at: float  # wall-clock, display only
    expires_at_monotonic: float  # monotonic, authoritative expiry check
    single_use: bool = True
    consumed: bool = False
    issuer_signature: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def to_record(self) -> dict[str, Any]:
        exp_iso = datetime.datetime.fromtimestamp(
            self.expires_at,
            tz=datetime.UTC,
        ).isoformat()
        return {
            "tool": self.tool,
            "target": self.target,
            "arguments_hash": self.arguments_hash,
            "risk": self.risk.value,
            "expires_at": exp_iso,
        }

    def verify_for(
        self, tool: str, arguments: dict[str, Any] | None, now: float | None = None
    ) -> tuple[bool, str]:
        # Authoritative expiry uses monotonic clock (immune to NTP/DST/manual jumps)
        ts = time.monotonic() if now is None else now
        if self.single_use and self.consumed:
            return False, "Approval token already consumed; fresh confirmation required."
        if ts > self.expires_at_monotonic:
            return False, "Approval token expired; fresh confirmation required."
        if tool != self.tool:
            return False, f"Approval tool mismatch (approved '{self.tool}', attempted '{tool}')."
        actual_hash = compute_arguments_hash(tool, arguments)
        if actual_hash != self.arguments_hash:
            return False, (
                "Approval arguments changed after confirmation "
                f"(approved {self.arguments_hash[:12]} != actual {actual_hash[:12]})."
            )
        # No authenticated issuer is wired to this legacy token type. Matching
        # fields and a callback are not proof of an authoritative grant.
        if not _trusted_issuer_available():
            return False, "Denied: approval token has no trusted issuer backing."
        # Issuer binding (issue #41): only tokens minted via mint_approval_token
        # carry a valid HMAC signature; self-constructed tokens are rejected.
        expected = _token_signature(
            self.tool, self.target, self.arguments_hash, self.risk, self.expires_at_monotonic
        )
        if not self.issuer_signature or not hmac.compare_digest(
            self.issuer_signature, expected
        ):
            return False, "Denied: approval token lacks a valid issuer signature."
        return True, ""

    def consume(self) -> None:
        self.consumed = True

    def verify_and_consume_atomic(
        self,
        tool: str,
        arguments: dict[str, Any] | None,
        now: float | None = None,
    ) -> tuple[bool, str]:
        with self._lock:
            ok, err = self.verify_for(tool, arguments, now=now)
            if not ok:
                return False, err
            self.consumed = True
            return True, ""


def infer_target(tool: str, arguments: dict[str, Any] | None) -> str:
    args = arguments or {}
    for key in (
        "path",
        "src",
        "dst",
        "dest",
        "mount_dir",
        "video_device",
        "webhook_url",
        "url",
        "server_name",
        "app_name",
        "unit_name",
        "unit",
        "mime_type",
        "recipient",
        "slug",
        "serial",
        "title",
        "goal",
        "target_text",
        "command",
        "script",
        "selector",
        "query",
        "name",
    ):
        if args.get(key):
            return str(args[key])[:120]
    static_targets = {
        "run_shell_command": "sandbox-shell",
        "run_python_sandbox": "sandbox-shell",
        "transcribe_system_audio": "system-audio",
        "start_ipad_sidecar_weylus": "ipad-sidecar",
        "control_airplay_mirror": "airplay-mirror",
        "respond_ios_notification": "ios-ancs",
    }
    if tool in static_targets:
        return static_targets[tool]
    return "desktop"


def request_bound_approval(
    tool: str,
    arguments: dict[str, Any] | None,
    approval_cb: ApprovalCallback | None,
    *,
    title: str | None = None,
    target: str | None = None,
    active_window: str = "",
    extra_warning: str = "",
    ttl_seconds: float = 60.0,
) -> tuple[ApprovalToken | None, str | None]:
    """Build a legacy approval prompt but deny without a trusted issuer.

    A Boolean callback is not an authenticated issuer or a broker grant.
    """
    if approval_cb is None:
        return None, f"Denied: '{tool}' requires interactive user approval."

    risk = classify_risk(tool, arguments, active_window=active_window)
    tgt = target or infer_target(tool, arguments)
    arg_hash = compute_arguments_hash(tool, arguments)
    ttl = max(5.0, min(300.0, float(ttl_seconds)))
    expires_at = time.time() + ttl  # wall-clock, display only
    expires_at_monotonic = time.monotonic() + ttl  # monotonic, authoritative

    token = mint_approval_token(
        tool,
        arguments,
        target=tgt,
        risk=risk,
        ttl_seconds=ttl,
        arguments_hash=arg_hash,
    )
    expires_at = token.expires_at
    expires_at_monotonic = token.expires_at_monotonic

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
    except Exception as exc:
        log.warning("approval_cb raised (%s) — failing closed", exc)
        return None, "Denied: approval callback raised (fail-closed)."
    if not approved:
        return None, "Cancelled by user."
    # A Boolean callback is not an authenticated issuer or a broker grant.
    if not _trusted_issuer_available():
        return None, "Denied: trusted approval issuer unavailable."
    return token, None


def verify_and_consume(
    token: ApprovalToken | None,
    tool: str,
    arguments: dict[str, Any] | None,
    *,
    now: float | None = None,
) -> tuple[bool, str]:
    if token is None:
        return False, f"Denied: Missing bound approval token for '{tool}'."
    if type(token) is not ApprovalToken:
        return False, "Denied: invalid approval token."
    return token.verify_and_consume_atomic(tool, arguments, now=now)


class ApprovalEngine:
    """Legacy synchronous autonomy bridge; unbacked callbacks fail closed.

    There is no authenticated broker integration for this bridge. Showing a
    hash to an arbitrary callback does not authorize execution.
    """

    def __init__(self, approval_cb: Callable[[str, str], bool] | None = None):
        self._approval_cb = approval_cb
        self._pending: dict[str, ApprovalToken] = {}

    def request_sync(
        self,
        *,
        tool: str,
        arguments_hash: str,
        context: str,
        timeout: int = 300,
    ) -> bool:
        if not tool or not arguments_hash:
            return False
        if self._approval_cb is None:
            # Fail-closed in headless / background mode when no interactive UI approver is attached
            return False

        # Bind the hash: create a token and store it keyed by arguments_hash
        risk = TOOL_RISK_MAP.get(tool, RiskLevel.SECURITY_SENSITIVE)
        ttl = max(5.0, min(300.0, float(timeout)))
        token = mint_approval_token(
            tool,
            target=f"autonomy:{tool}",
            risk=risk,
            ttl_seconds=ttl,
            arguments_hash=arguments_hash,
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

        if not approved:
            self._pending.pop(arguments_hash, None)
            return False

        # Verify the binding: only succeed if the stored hash matches what was approved
        stored = self._pending.pop(arguments_hash, None)
        if stored is None or stored.arguments_hash != arguments_hash:
            return False
        # This legacy callback cannot supply authenticated broker authority.
        return _trusted_issuer_available()
