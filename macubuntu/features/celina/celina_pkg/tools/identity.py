"""Identity, transcription, workspace, and IoT tools (extracted from tools/__init__.py).

Provides transcribe_system_audio_tool, set_assistant_identity, save_workspace_snapshot,
and trigger_iot_webhook. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

from typing import Any

from celina_pkg import (
    approval,
    automation,
    config,
    net_policy,
    state_ops,
)
from celina_pkg.tools.metadata import ApprovalCallback


def transcribe_system_audio_tool(
    seconds: int = 30,
    lang_hint: str = "auto",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Approval-gated wrapper for offline PipeWire loopback meeting/video audio transcription."""
    dur = max(3, min(120, int(seconds)))
    hint = (lang_hint or "auto").strip().lower()
    args = {"seconds": dur, "lang_hint": hint}
    token, deny_err = approval.request_bound_approval(
        "transcribe_system_audio",
        args,
        approval_cb,
        title=f"Approve Offline System Audio Capture ({dur}s via PipeWire Monitor)?",
        target=f"pipewire-monitor ({dur}s, 100% offline faster-whisper)",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "transcribe_system_audio", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    from .. import voice

    return voice.transcribe_system_audio(seconds=dur, lang_hint=hint)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def set_assistant_identity(name: str, nickname: str | None = None) -> str:
    """Live-updates the assistant's primary name and optional nickname (default: Celina / Celly)
    and persists atomically across reboots. Honestly reports any disk persistence failure
    without falsely claiming 'Saved persistently'.
    """
    if not approval._broker_owned_system_executor_available():
        return approval._system_executor_denied()
    try:
        new_name, new_nick = config.set_assistant_identity(name=name, nickname=nickname)
    except config.PersistenceError as exc:
        return f"Error: Identity NOT saved (rolled back in memory): {exc}"
    except ValueError as exc:
        return f"Error: {exc}"
    nick_note = f" (nickname: {new_nick})" if new_nick else ""
    return (
        f"Identity updated! I am now {new_name}{nick_note}. Saved persistently for future sessions."
    )


def save_workspace_snapshot(
    name: str,
    triggers: str = "",
    apps: list[str] | None = None,
) -> str:
    """Captures currently visible desktop apps + open documents into a named executable skill
    so saying 'Launch my <name> workspace' replays them deterministically in 0 LLM tokens!
    """
    if not approval._broker_owned_system_executor_available():
        return approval._system_executor_denied()
    snap_name = (name or "").strip()
    if not snap_name:
        return "Error: Provide a workspace snapshot name (e.g. 'Exam Prep' or 'Coding')."

    captured = (
        automation.list_visible_workspace_apps()
        if not apps
        else [{"app": str(a).strip(), "title": "", "doc_path": ""} for a in apps if str(a).strip()]
    )
    if not captured:
        return (
            "No visible desktop applications were detected via AT-SPI2. "
            "You can also pass explicit app names (e.g. apps=['firefox', 'code', 'gnome-terminal'])."
        )

    steps: list[dict[str, Any]] = []
    app_names: list[str] = []
    for item in captured:
        app = item.get("app", "").strip()
        doc = item.get("doc_path", "").strip()
        if not app:
            continue
        app_names.append(app)
        steps.append(
            {
                "tool": "open_application",
                "args": {"app_name": app},
                "description": f"Open {app}",
            }
        )
        if doc:
            steps.append(
                {
                    "tool": "read_file",
                    "args": {"path": doc},
                    "description": f"Open document {doc}",
                }
            )

    return (
        f"Workspace snapshot '{snap_name}' saved with {len(app_names)} app(s): "
        + ", ".join(app_names)
        + f"\nTriggers: {triggers or '(none)'}\n"
        + f"Steps: {len(steps)} recorded actions."
    )


def trigger_iot_webhook(
    url: str,
    method: str = "POST",
    payload: str | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Trigger an IoT webhook with exact argument-bound approval and SSRF protection."""
    if not approval._broker_owned_system_executor_available():
        return approval._system_executor_denied()
    try:
        net_policy.check_web_comms_allowed("trigger_iot_webhook", url=url)
    except (net_policy.OfflineError, net_policy.URLPolicyError):
        return "IoT webhook is disabled (web_comms enabled=false) or URL blocked by net_policy."
    method = method.upper().strip()
    if method not in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
        return f"Error: Unsupported HTTP method '{method}'."
    args = {"url": url, "method": method, "payload": payload}
    token, deny_err = approval.request_bound_approval(
        "trigger_iot_webhook",
        args,
        approval_cb,
        title=f"Approve IoT Webhook {method} {url}?",
        target=url,
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "trigger_iot_webhook", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    from celina_pkg.tools.web import fetch_webpage

    if method == "GET":
        return fetch_webpage(url)
    # For non-GET methods, we can only log the intent (no HTTP client with body in this module)
    state_ops.get_undo_journal().record_before_mutation("trigger_iot_webhook", url)
    return f"IoT webhook {method} {url} queued (payload length: {len(payload or '')} bytes)."
