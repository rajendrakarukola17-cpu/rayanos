"""Direct synthetic input helpers deny before any actuator discovery."""

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import automation


@pytest.mark.parametrize("method,args", [
    ("_exec_move_and_click", (12, 34)),
    ("_exec_scroll", ("down", 1)),
    ("_exec_drag", (1, 2, 3, 4)),
    ("_exec_hotkey", ("ctrl+c",)),
    ("_exec_type", ("fixture",)),
])
def test_low_level_input_does_not_reach_portal_or_commands(monkeypatch, method, args):
    """No portal discovery, input policy callback, or process invocation."""
    calls = []
    monkeypatch.setattr(automation, "_is_wayland", lambda: calls.append("display") or False)
    monkeypatch.setattr(automation.input_broker, "check_allowed", lambda **k: (True, ""))
    monkeypatch.setattr(automation.shutil, "which", lambda *_: calls.append("which") or "/fake")
    monkeypatch.setattr(automation.subprocess, "run", lambda *a, **k: calls.append("run"))
    result = getattr(automation, method)(*args)
    assert "denied" in result.lower()
    assert calls == []


def test_direct_clipboard_paste_denied_before_process(monkeypatch):
    """Clipboard contents cannot be read, written or pasted from this helper."""
    calls = []
    monkeypatch.setattr(automation.shutil, "which", lambda *_: calls.append("which") or "/fake")
    monkeypatch.setattr(automation.subprocess, "run", lambda *a, **k: calls.append("run"))
    monkeypatch.setattr(automation, "_exec_hotkey", lambda *_: calls.append("hotkey") or "fake")
    ok, _combo, message = automation._wayland_clipboard_paste("fixture")
    assert not ok
    assert "denied" in message.lower()
    assert calls == []


def test_direct_atspi_action_denied_before_desktop(monkeypatch):
    """Direct AT-SPI action cannot inspect or actuate the desktop."""
    calls = []
    monkeypatch.setattr(automation, "_safe_get_atspi_desktop", lambda: calls.append("desktop") or (None, None))
    ok, message = automation._try_atspi_direct_action("fixture")
    assert not ok
    assert "denied" in message.lower()
    assert calls == []
