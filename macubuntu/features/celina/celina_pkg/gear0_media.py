"""Celina AI (Celly) - Gear 0 Media (Update 19)

Local media playback control via MPRIS (Spotify, VLC, etc.) and system volume.
Zero cloud, sub-5ms.

Examples:
  - "Play music"
  - "Pause playback"
  - "Next track"
  - "Volume up"

"""

from __future__ import annotations

import shutil
import subprocess

_MEDIA_PLAY_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:play|resume|start)\s+(?:music|playback|media)\??$",
    __import__("re").IGNORECASE,
)
_MEDIA_PAUSE_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:pause|stop)\s+(?:music|playback|media)\??$",
    __import__("re").IGNORECASE,
)
_MEDIA_NEXT_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:next|skip)\s+(?:track|song)\??$",
    __import__("re").IGNORECASE,
)
_MEDIA_PREV_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:previous|prev)\s+(?:track|song)\??$",
    __import__("re").IGNORECASE,
)
_VOLUME_UP_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:volume\s+up|turn\s+up\s+the\s+volume)\??$",
    __import__("re").IGNORECASE,
)
_VOLUME_DOWN_RE = __import__("re").compile(
    r"^(?:please\s+)?(?:volume\s+down|turn\s+down\s+the\s+volume)\??$",
    __import__("re").IGNORECASE,
)


def _broker_owned_media_executor_available() -> bool:
    """No authenticated broker-owned media executor is wired here yet."""
    return False


def _mpris_command(command: str) -> str:
    """Send an MPRIS command only after broker-owned execution is available."""
    if not _broker_owned_media_executor_available():
        return "Denied: trusted broker-owned media execution is unavailable."
    if not shutil.which("playerctl"):
        return "Media control unavailable (playerctl not found)."
    try:
        result = subprocess.run(
            ["playerctl", command],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return f"✓ Media: {command}"
        return f"Media command '{command}' failed (no player active?)."
    except Exception as exc:
        return f"Media command failed: {exc}"


def media_play() -> str:
    """Play/resume media."""
    return _mpris_command("play")


def media_pause() -> str:
    """Pause media."""
    return _mpris_command("pause")


def media_next() -> str:
    """Next track."""
    return _mpris_command("next")


def media_previous() -> str:
    """Previous track."""
    return _mpris_command("previous")


def media_volume_up() -> str:
    """Increase system volume only with a broker-owned executor."""
    if not _broker_owned_media_executor_available():
        return "Denied: trusted broker-owned media execution is unavailable."
    try:
        if shutil.which("pactl"):
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "🔊 Volume up."
        if shutil.which("amixer"):
            subprocess.run(
                ["amixer", "set", "Master", "5%+"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "🔊 Volume up."
        return "Volume control unavailable (no audio tools found)."
    except Exception as exc:
        return f"Volume up failed: {exc}"


def media_volume_down() -> str:
    """Decrease system volume only with a broker-owned executor."""
    if not _broker_owned_media_executor_available():
        return "Denied: trusted broker-owned media execution is unavailable."
    try:
        if shutil.which("pactl"):
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "🔉 Volume down."
        if shutil.which("amixer"):
            subprocess.run(
                ["amixer", "set", "Master", "5%-"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "🔉 Volume down."
        return "Volume control unavailable (no audio tools found)."
    except Exception as exc:
        return f"Volume down failed: {exc}"


# ---------------------------------------------------------------------------
# Master dispatch
# ---------------------------------------------------------------------------


def gear0_media_classify(query: str) -> str | None:
    """Classify query into a media handler name, or None."""
    low = query.strip().lower()
    if _MEDIA_PLAY_RE.match(low):
        return "play"
    if _MEDIA_PAUSE_RE.match(low):
        return "pause"
    if _MEDIA_NEXT_RE.match(low):
        return "next"
    if _MEDIA_PREV_RE.match(low):
        return "previous"
    if _VOLUME_UP_RE.match(low):
        return "volume_up"
    if _VOLUME_DOWN_RE.match(low):
        return "volume_down"
    return None


def gear0_media_execute(handler: str, query: str, dry_run: bool = False, **kwargs) -> str | None:
    """Refuse direct media actuation until broker-owned execution exists.

    The direct media helpers also fail closed without a broker-owned executor.
    This is a temporary in-process denial, not OS confinement. A simulation
    describes the requested action without calling it.
    """
    if type(handler) is not str or handler not in {
        "play",
        "pause",
        "next",
        "previous",
        "volume_up",
        "volume_down",
    }:
        return None
    if dry_run:
        return f"Dry-run: would perform media action '{handler}'; no media command was sent."
    return "Denied: media actions require broker-owned execution."


__all__ = [
    "gear0_media_classify",
    "gear0_media_execute",
    "media_next",
    "media_pause",
    "media_play",
    "media_previous",
    "media_volume_down",
    "media_volume_up",
]
