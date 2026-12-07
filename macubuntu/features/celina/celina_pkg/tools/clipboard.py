"""Clipboard and timer tools (extracted from tools/__init__.py).

All names are re-exported from ``celina_pkg.tools.__init__`` for backward
compatibility. Depends on ``celina_pkg.tools.process`` for broker-executor
seams and ``run_capture``.
"""

import datetime
import shutil
import subprocess
import time

from celina_pkg import config
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _clipboard_child_env,
    _system_executor_denied,
    run_capture,
)


def get_clipboard() -> str:
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if not shutil.which("wl-paste"):
        return "Error: wl-clipboard (wl-paste) is not installed."
    content = run_capture(["wl-paste", "--no-newline"], timeout=3, extra_env=_clipboard_child_env())
    if not content:
        return "Clipboard is empty."
    return content[:1500] + ("...[truncated]" if len(content) > 1500 else "")


def get_highlighted_text() -> str:
    """Reads currently highlighted text from Wayland primary selection without Ctrl+C."""
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if not shutil.which("wl-paste"):
        return "Error: wl-clipboard (wl-paste) is not installed."
    content = run_capture(
        ["wl-paste", "--primary", "--no-newline"],
        timeout=3,
        extra_env=_clipboard_child_env(),
    )
    if not content:
        # Graceful fallback: inform model if nothing is highlighted
        return "No text is currently highlighted (primary selection is empty)."
    return content[:2000] + ("...[truncated]" if len(content) > 2000 else "")


def set_clipboard(text: str) -> str:
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    if not shutil.which("wl-copy"):
        return "Error: wl-clipboard (wl-copy) is not installed."
    try:
        subprocess.run(["wl-copy"], input=text, text=True, timeout=3, check=False)  # noqa: S607  # wl-copy validated via shutil.which before execution
        return "Copied text to clipboard."
    except Exception as exc:
        return f"Error copying to clipboard: {exc}"


def set_timer(seconds: int, message: str = "Timer finished!") -> str:
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    sec = int(seconds)
    if sec < 1 or sec > 86400 * 7:
        return "Timer duration must be between 1 second and 7 days."
    trigger_at = time.time() + sec
    from celina_pkg import memory

    memory.get_db().add_reminder(message, trigger_at)
    due_str = datetime.datetime.fromtimestamp(trigger_at).strftime("%I:%M:%S %p")
    return f"Reminder set for {due_str}: {message}"
