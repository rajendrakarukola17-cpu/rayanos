"""Media playback control tools (extracted from tools/__init__.py).

Provides MPRIS2 D-Bus media control, playerctl fallback, and media title
lookup. All names are re-exported from ``celina_pkg.tools.__init__`` for
backward compatibility.
"""

import shutil
import subprocess
import threading
import time

import logging

from celina_pkg import automation, command_runner, config

log = logging.getLogger("celina.tools")
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _system_executor_denied,
    run_capture,
)

_MPRIS_METHOD_MAP: dict[str, str] = {
    "play": "Play",
    "pause": "Pause",
    "play-pause": "PlayPause",
    "next": "Next",
    "previous": "Previous",
    "stop": "Stop",
}


def _mpris_dbus_control(act: str) -> tuple[bool, str]:
    """Sends an MPRIS2 Player command directly over GNOME Session D-Bus (0 extra packages!).
    Prioritizes browser players (Firefox/Chrome/Brave) & paused players when `act == 'play'`.
    Returns (handled_ok, human_status).
    """
    if act != "status" and not _broker_owned_system_executor_available():
        return False, _system_executor_denied()
    method = _MPRIS_METHOD_MAP.get(act)
    try:
        import gi  # type: ignore[import-not-found]  # gi is GTK C extension; only available on Linux with PyGObject installed

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib  # type: ignore[import-not-found]  # gi.repository is GTK C extension

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        names_var = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        players = [n for n in names_var.unpack()[0] if n.startswith("org.mpris.MediaPlayer2.")]
        if not players:
            return False, "no_mpris_players"

        def _get_status(pbus: str) -> str:
            try:
                v = bus.call_sync(
                    pbus,
                    "/org/mpris/MediaPlayer2",
                    "org.freedesktop.DBus.Properties",
                    "Get",
                    GLib.Variant("(ss)", ("org.mpris.MediaPlayer2.Player", "PlaybackStatus")),
                    None,
                    Gio.DBusCallFlags.NONE,
                    400,
                    None,
                )
                return str(v.unpack()[0] or "")
            except Exception:
                return ""

        if act == "status":
            parts = [f"{p.split('.')[-1]}={_get_status(p) or 'Unknown'}" for p in players]
            return True, ", ".join(parts)

        if not method:
            return False, "unsupported"

        # Prefer browser players (firefox/chromium/chrome/brave) and paused/stopped players for 'play'
        def _rank(pbus: str) -> tuple[int, int]:
            low = pbus.lower()
            is_browser = (
                0
                if any(
                    b in low for b in ("firefox", "chromium", "chrome", "brave", "vivaldi", "edge")
                )
                else 1
            )
            st = _get_status(pbus).lower()
            if act == "play":
                want = 0 if st in {"paused", "stopped"} else 1
            elif act == "pause":
                want = 0 if st == "playing" else 1
            else:
                want = 0
            return (want, is_browser)

        ordered = sorted(players, key=_rank)
        fired: list[str] = []
        for pbus in ordered:
            try:
                bus.call_sync(
                    pbus,
                    "/org/mpris/MediaPlayer2",
                    "org.mpris.MediaPlayer2.Player",
                    method,
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    500,
                    None,
                )
                fired.append(pbus.removeprefix("org.mpris.MediaPlayer2."))
                if act in {"play", "pause", "play-pause", "next", "previous"}:
                    break
            except Exception:  # noqa: S112  # Intentional: catch-and-continue for optional dependency; failure is non-fatal
                continue

        if fired:
            time.sleep(0.15)
            ver = _get_status(ordered[0])
            ver_s = f" (verified state: {ver})" if ver else ""
            return True, f"Media command '{act}' executed on {fired[0]}{ver_s}."
        return False, "dbus_call_failed"
    except Exception:
        return False, "dbus_unavailable"


def _kick_browser_media_play_async() -> None:
    """Lightweight daemon thread launched right after opening a direct YouTube watch URL.
    Waits briefly for Firefox/Chrome to mount the video player, then fires MPRIS D-Bus
    `Play` (or AT-SPI2 Play button activation) so playback starts hands-free!
    """
    if not _broker_owned_system_executor_available():
        return
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("CELINA_DRY_RUN") == "1":
        return

    def _worker() -> None:
        import os as _os  # noqa: PLC0415  # imported inside worker to avoid top-level cost

        for delay in (2.2, 1.5, 1.8):
            time.sleep(delay)
            ok, msg = _mpris_dbus_control("play")
            if ok and "Playing" in msg:
                return
            if ok:
                return
        # Final safe accessibility fallback (no raw uinput) if browser hid MPRIS behind autoplay shield
        try:
            automation._try_atspi_direct_action("Play")
        except Exception as exc:
            log.debug("Autoplay AT-SPI2 fallback skipped: %s", exc)

    t = threading.Thread(target=_worker, name="celina-autoplay-kick", daemon=True)
    t.start()


def control_media(action: str) -> str:
    """Controls MPRIS media via in-process D-Bus MPRIS first (0 forks), playerctl fallback, and browser Play fallback."""
    allowed = {"play", "pause", "play-pause", "next", "previous", "stop", "status"}
    act = (action or "").lower().strip()
    if act not in allowed:
        return f"Invalid media action '{action}'."
    if act != "status" and not _broker_owned_system_executor_available():
        return _system_executor_denied()

    # 1. Preferred: Direct GNOME Session D-Bus MPRIS2 (works even without playerctl!)
    dbus_ok, dbus_msg = _mpris_dbus_control(act)
    if dbus_ok:
        return dbus_msg

    # 2. Fallback: playerctl CLI if installed
    if shutil.which("playerctl"):
        if act == "status":
            r = command_runner.run_command(
                ["playerctl", "metadata", "--format", "{{status}}: {{artist}} - {{title}}"],
                timeout=2.0,
            )
            if not r.ok or not r.stdout or r.stdout.startswith("No players"):
                return "No active media player."
            return r.stdout  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        r = command_runner.run_command(["playerctl", act], timeout=2.0)
        if r.ok:
            st = command_runner.run_command(["playerctl", "status"], timeout=2.0)
            ver = f" (verified state: {st.stdout})" if st.ok and st.stdout else ""
            return f"Media command '{act}' executed{ver}."

    # Browser autoplay-shield note: control_media is Tier-1 (auto-execute) and therefore
    # intentionally does NOT fall back to an AT-SPI2 GUI click — that would be a
    # Tier-1 → Tier-2 escalation with no approval gate. Direct MPRIS/playerctl only.
    if act in {"play", "play-pause"}:
        return (
            "No active MPRIS media player responded yet — Firefox/Chrome's Autoplay Blocker may be holding the video paused. "
            "Run 'celina-turbo autoplay' once (or allow Audio & Video for YouTube next to the URL bar) so videos play hands-free!"
        )

    if act == "status":
        return "No active media player."
    return f"No active media player found for '{act}'."


def get_media_title() -> str:
    """Reads playing media title via in-process D-Bus MPRIS first (0 forks), falling back to playerctl."""
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        names_var = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        mpris_players = [
            n for n in names_var.unpack()[0] if n.startswith("org.mpris.MediaPlayer2.")
        ]
        if not mpris_players:
            return ""
        for player_bus in mpris_players:
            try:
                meta_var = bus.call_sync(
                    player_bus,
                    "/org/mpris/MediaPlayer2",
                    "org.freedesktop.DBus.Properties",
                    "Get",
                    gi.repository.GLib.Variant(
                        "(ss)", ("org.mpris.MediaPlayer2.Player", "Metadata")
                    ),
                    None,
                    Gio.DBusCallFlags.NONE,
                    500,
                    None,
                )
                meta = meta_var.unpack()[0]
                title = str(meta.get("xesam:title") or "").strip()
                if title:
                    return f"♪ {title}"
            except Exception:  # noqa: S112  # Intentional: catch-and-continue for optional dependency; failure is non-fatal
                continue
        return ""
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass

    if not shutil.which("playerctl"):
        return ""
    try:
        res = subprocess.run(  # noqa: S603  # shell=False; explicit allowlisted command list
            ["playerctl", "metadata", "--format", "♪ {{title}}"],  # noqa: S607  # Intentional: executable validated via shutil.which before subprocess call
            capture_output=True,
            text=True,
            timeout=2,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass
    return ""
