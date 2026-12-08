"""P0/P1: Complete inventory of Celina action entry points — fail-closed until broker verified.

Every tool that can have side effects must be listed here with:
- tool name (as exposed to LLM/router)
- module source
- risk tier (low/medium/high/critical)
- requires_broker (Tier-2 broker-mandatory)
- argument/target binding
- single-use grant requirement
- execution owner (broker-owned vs legacy)

This inventory is the source of truth for:
- Broker ActionSpec registration (approval_broker.py)
- Dispatch routing (dispatch.py)
- UI confirmation (approvalCard.js)
- Security audits and tests (test_action_entrypoints_*)

Until _trusted_issuer_available()==True and broker is independently verified on hardware,
all Tier-2 entries remain deny-by-default (fail-closed). Tests that patch legacy seams
are marked legacy_in_process and do NOT count as production broker verification.

Generated from tools/*.py scan at cbcac83 baseline; update when adding tools.
"""

from __future__ import annotations

from typing import Final

# Risk tiers align with approval.py RiskLevel
RISK_LOW = "low"  # read-only, no side effects
RISK_MEDIUM = "medium"  # local state change, reversible
RISK_HIGH = "high"  # system change, requires confirmation
RISK_CRITICAL = "critical"  # broker-mandatory, irreversible, cross-UID sensitive

# Entry point definition
ENTRYPOINTS: Final[dict[str, dict]] = {
    # Files / filesystem
    "list_files": {
        "module": "tools/files.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "directory path",
        "grant": "none",
    },
    "read_file": {
        "module": "tools/files.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "file path",
        "grant": "none",
    },
    "write_file": {
        "module": "tools/files.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "file path",
        "grant": "single-use, argument-bound",
    },
    "delete_file": {
        "module": "tools/files.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "file path",
        "grant": "single-use",
    },
    "find_files": {
        "module": "tools/files.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "directory",
        "grant": "none",
    },
    "grep_in_files": {
        "module": "tools/files.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "directory",
        "grant": "none",
    },
    # Shell / process
    "run_capture": {
        "module": "tools/process.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "command allowlist",
        "grant": "single-use, broker-owned executor",
    },
    "launch_detached": {
        "module": "tools/process.py",
        "risk": RISK_CRITICAL,
        "requires_broker": True,
        "target": "command",
        "grant": "single-use, broker-owned",
    },
    "run_shell": {
        "module": "tools/shell.py",
        "risk": RISK_CRITICAL,
        "requires_broker": True,
        "target": "shell command",
        "grant": "single-use, denied until broker verified",
    },
    # Apps
    "launch_app": {
        "module": "tools/apps.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "app id",
        "grant": "none",
    },
    "close_app": {
        "module": "tools/apps.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "app id",
        "grant": "none",
    },
    # Clipboard
    "copy_to_clipboard": {
        "module": "tools/clipboard.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "clipboard",
        "grant": "none",
    },
    "paste_from_clipboard": {
        "module": "tools/clipboard.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "clipboard",
        "grant": "none",
    },
    # System
    "set_volume": {
        "module": "tools/system.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "audio device",
        "grant": "none",
    },
    "set_brightness": {
        "module": "tools/system.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "display",
        "grant": "none",
    },
    "lock_screen": {
        "module": "tools/system.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "session",
        "grant": "none",
    },
    # Identity
    "set_fact": {
        "module": "tools/identity.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "fact key",
        "grant": "none",
    },
    "get_fact": {
        "module": "tools/identity.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "fact key",
        "grant": "none",
    },
    # Memory
    "memory_store": {
        "module": "gear0_memory.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "memory db",
        "grant": "none",
    },
    "memory_search": {
        "module": "gear0_memory.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "query",
        "grant": "none",
    },
    "memory_note_add": {
        "module": "gear0_memory.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "note",
        "grant": "none",
    },
    # Media
    "play_media": {
        "module": "tools/media.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "media file",
        "grant": "none",
    },
    "record_audio": {
        "module": "tools/media.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "microphone",
        "grant": "single-use",
    },
    # Web
    "fetch_page": {
        "module": "tools/web.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "URL",
        "grant": "none",
    },
    "web_search": {
        "module": "tools/web.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "query",
        "grant": "none",
    },
    # Vision
    "capture_screen": {
        "module": "tools/vision.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "screen",
        "grant": "none",
    },
    "describe_image": {
        "module": "tools/vision.py",
        "risk": RISK_LOW,
        "requires_broker": False,
        "target": "image",
        "grant": "none",
    },
    # Router / autonomy (central dispatcher - temporarily restricted, fast intents separate)
    "autonomy_create_task": {
        "module": "autonomy/engine.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "task",
        "grant": "single-use, session-bound",
    },
    "autonomy_cancel_task": {
        "module": "autonomy/supervisor.py",
        "risk": RISK_MEDIUM,
        "requires_broker": False,
        "target": "task id",
        "grant": "none",
    },
    # Tools router (legacy dispatcher - restricted)
    "router_dispatch": {
        "module": "tools/router.py",
        "risk": RISK_HIGH,
        "requires_broker": True,
        "target": "tool dispatch",
        "grant": "single-use, argument-bound, fail-closed until broker verified",
    },
}

# Tier-2 broker-mandatory tools (require authenticated broker grant)
TIER2_BROKER_MANDATORY = {k for k, v in ENTRYPOINTS.items() if v["requires_broker"]}

# All entry points count for audit
ENTRYPOINT_COUNT = len(ENTRYPOINTS)


# Fail-closed check: until _trusted_issuer_available() == True, all Tier-2 must deny
def is_broker_mandatory(tool: str) -> bool:
    """Check if tool requires broker grant (fail-closed default)."""
    return ENTRYPOINTS.get(tool, {}).get("requires_broker", True)  # unknown tools deny


def get_risk(tool: str) -> str:
    return ENTRYPOINTS.get(tool, {}).get("risk", RISK_HIGH)


__all__ = [
    "ENTRYPOINTS",
    "TIER2_BROKER_MANDATORY",
    "ENTRYPOINT_COUNT",
    "is_broker_mandatory",
    "get_risk",
]
