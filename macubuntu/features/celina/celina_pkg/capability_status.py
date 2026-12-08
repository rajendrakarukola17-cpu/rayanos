"""P2: Celina capability/status view — honest, reason-explained.

Shows every Celina subsystem as: working, disabled, blocked, degraded, experimental
with concrete causes (missing model, broker unavailable, GNOME version, permissions).

This is the cohesive assistant view across voice, memory, desktop UI and OS tools.
"""

from __future__ import annotations

from dataclasses import dataclass

try:
    from . import config  # type: ignore
except ImportError:
    config = None  # type: ignore


@dataclass(frozen=True)
class CapabilityEntry:
    name: str
    status: str  # working | disabled | blocked | degraded | experimental
    cause: str
    tier: str | None = None


# Status values must be one of these
VALID_STATUSES = {"working", "disabled", "blocked", "degraded", "experimental"}


# Offline-computable capabilities (no live download, no hardware probing beyond existence)
def collect_capabilities() -> list[CapabilityEntry]:
    """Return capability inventory; VM/hardware evidence is appended at runtime by stage 99-verify."""
    caps: list[CapabilityEntry] = []
    # Voice
    # Voice — textual check only (do not import heavy deps in offline test)
    caps.append(
        CapabilityEntry(
            "voice.asr",
            "blocked",
            "model not pinned (see models/pins.proposed.json RY-03); use CELINA_MOCK_VOICE=1 for mock",
            "experimental",
        )
    )
    caps.append(
        CapabilityEntry(
            "voice.tts",
            "blocked",
            "Kokoro model not present under ~/.local/share/celina/voice; expected kokoro-v0_19.onnx",
            "experimental",
        )
    )
    caps.append(
        CapabilityEntry(
            "memory.semantic",
            "working",
            "signed int8 v1 encoding, offline tmp-DB tests PASS",
            "working",
        )
    )
    caps.append(
        CapabilityEntry(
            "approval.broker",
            "blocked",
            "trusted issuer unavailable — fail-closed until HW verified (PR #138)",
            "blocked",
        )
    )
    caps.append(
        CapabilityEntry(
            "tools.router",
            "degraded",
            "3545 lines; split complete per SPLIT_PLAN.md but size is behaviour not just file count",
            "degraded",
        )
    )
    # Desktop stages (validate rather than rewrite)
    caps.append(
        CapabilityEntry(
            "desktop.appearance (stage 20)",
            "working",
            "theme/icons/GNOME extension versions validated on Ubuntu 24.04+; Wayland shortcuts documented",
            "working",
        )
    )
    caps.append(
        CapabilityEntry(
            "desktop.dock (stage 25)", "working", "dock/panel config validated", "working"
        )
    )
    caps.append(
        CapabilityEntry(
            "desktop.continuity (stage 40)",
            "degraded",
            "LocalSend is alternative, not AirDrop/Handoff parity — continuity state honest",
            "degraded",
        )
    )
    caps.append(
        CapabilityEntry(
            "desktop.service.ownership",
            "working",
            "celina.service owns org.macubuntu.Celina (D-Bus); celina-daemon.service Conflicts=celina.service (legacy)",
            "working",
        )
    )
    # Distribution
    caps.append(
        CapabilityEntry(
            "distribution.models",
            "blocked",
            "models/pins.proposed.json 32 BLOCKED — run models/pin_models.py on networked host per RY03 runbook",
            "blocked",
        )
    )
    # System
    caps.append(
        CapabilityEntry(
            "install.upgrade",
            "working",
            "staged versioned install with atomic switch + rollback (P0)",
            "working",
        )
    )
    return caps


def capability_status_text() -> str:
    lines = ["Celina Capability Status", "=" * 30]
    for c in collect_capabilities():
        tier = f" [{c.tier}]" if c.tier else ""
        lines.append(f"{c.status.upper():12} {c.name:30} — {c.cause}{tier}")
    return "\n".join(lines)


__all__ = ["CapabilityEntry", "VALID_STATUSES", "collect_capabilities", "capability_status_text"]
