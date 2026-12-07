"""Identity, transcription, workspace, and IoT tools (extracted from tools/__init__.py).

Provides transcribe_system_audio_tool, set_assistant_identity, save_workspace_snapshot,
and trigger_iot_webhook. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

from typing import Any

from celina_pkg import (
    api_actuators,
    approval,
    automation,
    config,
    net_policy,
    skills,
    state_ops,
)
from celina_pkg.tools.metadata import ApprovalCallback
from pathlib import Path
import json
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _system_executor_denied,
)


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
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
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
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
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
        steps.append({"tool": "open_application", "args": {"app_name": app}})
        if doc:
            steps.append({"tool": "open_document", "args": {"path": doc}})

    if not steps:
        return "Error: Could not extract any launchable apps for the snapshot."

    trig_list = [t.strip() for t in triggers.split(",") if t.strip()]
    for default_t in (
        f"{snap_name.lower()} workspace",
        f"launch {snap_name.lower()}",
        f"restore {snap_name.lower()}",
        snap_name.lower(),
    ):
        if default_t not in trig_list:
            trig_list.append(default_t)

    saved_msg = skills.learn_skill(
        name=f"Workspace: {snap_name}",
        steps=steps,
        triggers=trig_list,
        description=f"Saved desktop workspace snapshot ({', '.join(app_names)})",
    )
    return f"Saved Workspace Snapshot '{snap_name}' ({len(app_names)} apps: {', '.join(app_names)}).\n{saved_msg}"


def trigger_iot_webhook(
    webhook_url: str,
    payload_json: str = "",
    method: str = "POST",
    approval_cb: ApprovalCallback | None = None,
    allowlist_path: Path | None = None,
    resolver: net_policy.ResolverFn | None = None,
) -> str:
    """Triggers an explicitly allowlisted Home Assistant / Node-RED smart-home webhook (Tier 2).
    Protected by centralized net_policy IoT allowlist (host/port/method/scheme + cloud-metadata
    & Ollama blocks + no redirects) and exact argument-bound user approval.
    """
    raw_url = (webhook_url or "").strip()
    http_method = (method or "POST").strip().upper()

    body_data: dict[str, Any] | None = None
    if payload_json.strip():
        try:
            loaded = json.loads(payload_json)
            if isinstance(loaded, dict):
                body_data = loaded
            else:
                return "Error: payload_json must be a JSON object."
        except json.JSONDecodeError as exc:
            return f"Error: Invalid payload_json: {exc}"

    allowlist = net_policy.load_iot_allowlist(allowlist_path or config.IOT_ALLOWLIST_FILE)
    try:
        net_policy.validate_iot_url(raw_url, http_method, allowlist=allowlist, resolver=resolver)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by IoT network policy: {exc}"

    args = {"webhook_url": raw_url, "method": http_method, "payload": body_data}
    token, deny_err = approval.request_bound_approval(
        "trigger_iot_webhook",
        args,
        approval_cb,
        title="Approve Allowlisted IoT / Smart Home Webhook?",
        target=raw_url,
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "trigger_iot_webhook", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    try:
        resp = net_policy.safe_request(
            http_method,
            raw_url,
            policy="iot",
            allow_redirects=False,
            max_bytes=256_000,
            timeout=(4.0, 8.0),
            headers={"User-Agent": "Celina-IoT-Bridge/4.3"},
            json_body=body_data if http_method != "GET" else None,
            iot_allowlist=allowlist,
            resolver=resolver,
        )
        msg = f"IoT webhook HTTP {resp.status_code}: {(resp.text or 'OK').strip()[:400]}"
        api_actuators._record_api_evidence(
            "trigger_iot_webhook",
            {"url": raw_url, "method": http_method},
            "ok",
            msg,
        )
        return msg
    except net_policy.URLPolicyError as exc:
        return f"Blocked by IoT network policy: {exc}"
    except Exception as exc:
        api_actuators._record_api_evidence(
            "trigger_iot_webhook",
            {"url": raw_url, "method": http_method},
            "error",
            str(exc),
        )
        return f"IoT webhook error: {exc}"
