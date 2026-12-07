"""System info, hardware, audio, and brightness tools (extracted from tools/__init__.py).

All names are re-exported from ``celina_pkg.tools.__init__`` for backward
compatibility. Depends on ``celina_pkg.tools.process`` for `run_capture` and
broker-executor seams.
"""

import json
import shutil
from pathlib import Path

from celina_pkg import config, command_runner, net_policy, os_events
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _run_capture_env,
    _system_executor_denied,
    run_capture,
)

# Make sibling celina_hardware package importable in both repo & installed layouts
_HW_PARENT = str(Path(__file__).resolve().parent.parent.parent)
import sys as _sys

if _HW_PARENT not in _sys.path:
    _sys.path.insert(0, _HW_PARENT)
from types import ModuleType

_celina_hardware: ModuleType | None = None
try:
    import celina_hardware as _celina_hardware_mod

    _celina_hardware = _celina_hardware_mod
except Exception:
    pass


def get_system_stats() -> str:
    """Returns uptime, RAM, ZRAM, battery, and top 5 CPU processes."""
    uptime = run_capture(["uptime", "-p"])
    mem = run_capture(["free", "-h"])
    zram = run_capture(["zramctl", "--output", "NAME,DISKSIZE,DATA,COMPR,TOTAL"])
    top_procs = run_capture(["ps", "-eo", "comm,%cpu,%mem", "--sort=-%cpu"])
    top_lines = "\n".join(top_procs.splitlines()[:6])

    battery = "Desktop / AC"
    power_dir = Path("/sys/class/power_supply")
    if power_dir.exists():
        for bat in sorted(power_dir.glob("BAT*")):
            cap = bat / "capacity"
            status = bat / "status"
            if cap.exists():
                pct = cap.read_text(encoding="utf-8").strip()
                st = status.read_text(encoding="utf-8").strip() if status.exists() else ""
                battery = f"{pct}% ({st})" if st else f"{pct}%"
                break

    parity_line = ""
    try:
        parity_line = f"\nOS Parity: {os_events.get_os_parity_health()['summary']}"
    except Exception:
        parity_line = ""

    return (
        f"Uptime: {uptime}\nBattery: {battery}{parity_line}\n\n"
        f"Memory:\n{mem}\n\nZRAM:\n{zram}\n\nTop Processes:\n{top_lines}"
    )


def _is_public_http_url(url: str) -> bool:
    """Delegates strictly to centralized SSRF/DNS/IP net_policy."""
    try:
        net_policy.validate_public_url(url)
        return True
    except net_policy.URLPolicyError:
        return False


def get_hardware_capabilities() -> str:
    """Returns live UPower, PipeWire, NetworkManager, BlueZ, Portal & Biometric capabilities."""
    if _celina_hardware is None:
        return "Hardware capability layer unavailable in this environment."
    return json.dumps(_celina_hardware.get_hardware().describe_capabilities(), indent=2)


def route_app_audio(app_name: str, output_device: str) -> str:
    """Routes a specific app's live PipeWire audio stream to a chosen output sink (e.g. Bluetooth)."""
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if _celina_hardware is None:
        return "Error: Hardware audio routing adapter unavailable."
    return _celina_hardware.get_hardware().routing.route_app_audio(app_name, output_device).message  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def set_volume(
    level: int | None = None,
    delta: int | None = None,
    mute: bool | None = None,
) -> str:
    """Controls system audio volume/mute via celina_hardware PipeWire adapter with read-after-write verification."""
    if (
        level is not None or delta is not None or mute is not None
    ) and not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if _celina_hardware is not None:
        hw = _celina_hardware.get_hardware()
        if level is None and delta is None and mute is None:
            st = hw.audio.get_state()
            if st.status != _celina_hardware.CapabilityStatus.HEALTHY:
                return f"Error: {st.detail or 'No supported audio mixer found.'}"
            return f"Volume: {st.volume_percent}% ({'muted' if st.muted else 'unmuted'}) via {st.backend}."
        res = hw.audio.set_volume(level=level, delta=delta, mute=mute)
        return res.message  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    messages: list[str] = []
    if mute is not None:
        if shutil.which("wpctl"):
            r = command_runner.run_command(
                ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if mute else "0"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append("Audio muted." if mute else "Audio unmuted.")
        elif shutil.which("pactl"):
            r = command_runner.run_command(
                ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if mute else "0"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append("Audio muted." if mute else "Audio unmuted.")
        else:
            return "Error: No supported audio mixer found (wpctl/pactl)."

    if level is not None:
        clamped = max(0, min(100, int(level)))
        if shutil.which("wpctl"):
            r = command_runner.run_command(
                ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{clamped}%"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append(f"Volume set to {clamped}%.")
        elif shutil.which("pactl"):
            r = command_runner.run_command(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{clamped}%"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append(f"Volume set to {clamped}%.")
        else:
            return "Error: No supported audio mixer found."
    elif delta is not None:
        step = max(-50, min(50, int(delta)))
        sign = "+" if step >= 0 else "-"
        mag = abs(step)
        if shutil.which("wpctl"):
            r = command_runner.run_command(
                ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{mag}%{sign}"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append(f"Volume adjusted by {sign}{mag}%.")
        elif shutil.which("pactl"):
            r = command_runner.run_command(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{mag}%"]
            )
            if not r.ok:
                return f"Error: {getattr(r, 'error', None) or r.stderr}"
            messages.append(f"Volume adjusted by {sign}{mag}%.")
        else:
            return "Error: No supported audio mixer found."

    return " ".join(messages) if messages else "Specify level (0-100), delta, or mute."


def set_brightness(level: int) -> str:
    """Sets screen brightness via celina_hardware with read-after-write verification."""
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if _celina_hardware is not None:
        return _celina_hardware.get_hardware().set_brightness(int(level)).message  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if not shutil.which("brightnessctl"):
        return "Error: brightnessctl is not installed."
    clamped = max(5, min(100, int(level)))
    res = command_runner.run_command(["brightnessctl", "set", f"{clamped}%"], timeout=5.0)
    if not res.ok:
        err_txt = (
            getattr(res, "error", None)
            or res.stderr
            or res.stdout
            or getattr(res, "error", None)
            or res.stderr
        )
        if "Permission denied" in err_txt:
            return "Error: Brightness permission denied. Reboot once so the 'video' group change takes effect."
        return f"Error: Failed to set brightness ({err_txt})."
    return f"Screen brightness set to {clamped}%."
