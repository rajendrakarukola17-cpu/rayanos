"""Selected direct system-tool actuators cannot bypass the missing broker."""

from unittest.mock import MagicMock

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import tools


@pytest.mark.parametrize("entry,args,kwargs", [
    ("route_app_audio", ("fixture", "sink"), {}),
    ("set_volume", (), {"level": 42}),
    ("set_volume", (), {"delta": 5}),
    ("set_volume", (), {"mute": True}),
    ("set_brightness", (40,), {}),
    ("control_connectivity", ("wifi", "on"), {}),
    ("control_connectivity", ("bluetooth", "off"), {}),
    ("control_media", ("play",), {}),
    ("control_media", ("pause",), {}),
    ("set_clipboard", ("fixture-secret",), {}),
    ("get_clipboard", (), {}),
    ("get_highlighted_text", (), {}),
    ("open_url_safe", ("https://example.com",), {}),
    ("open_application", ("browser",), {}),
    ("_open_media_play", ("spotify", "fixture"), {}),
    ("set_timer", (10, "fixture"), {}),
    ("remember_fact", ("fixture", "value"), {}),
    ("link_knowledge", ("a", "b", "c"), {}),
    ("manage_goal", (), {"title": "fixture"}),
    ("set_assistant_identity", ("fixture",), {}),
    ("save_workspace_snapshot", ("fixture",), {"apps": ["browser"]}),
])
def test_direct_tool_denies_before_any_backend(monkeypatch, entry, args, kwargs):
    hardware = MagicMock()
    calls = []
    monkeypatch.setattr(tools, "_celina_hardware", hardware)
    monkeypatch.setattr(tools.shutil, "which", lambda *_: calls.append("which") or "/fake")
    monkeypatch.setattr(tools.command_runner, "run_command", lambda *a, **k: calls.append("command"))
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **k: calls.append("run"))
    monkeypatch.setattr(tools, "run_capture", lambda *a, **k: calls.append("capture") or "fixture")
    monkeypatch.setattr(tools, "launch_detached", lambda *a, **k: calls.append("launch") or True)
    monkeypatch.setattr(tools, "_mpris_dbus_control", lambda *_: calls.append("dbus") or (True, "fake"))
    monkeypatch.setattr(tools.memory, "get_db", lambda: calls.append("db") or MagicMock())
    monkeypatch.setattr(tools.config, "set_assistant_identity", lambda **kw: calls.append("identity") or ("fake", ""))
    monkeypatch.setattr(tools.skills, "learn_skill", lambda **kw: calls.append("learn") or "fake")
    result = getattr(tools, entry)(*args, **kwargs)
    assert result.startswith("Denied:")
    assert calls == []
    assert hardware.mock_calls == []


def test_launch_detached_denies_before_executable_discovery(monkeypatch):
    calls = []
    monkeypatch.setattr(tools.shutil, "which", lambda *_: calls.append("which") or "/fake")
    monkeypatch.setattr(tools.subprocess, "Popen", lambda *a, **k: calls.append("popen"))
    assert tools.launch_detached(["any-command", "fixture"]) is False
    assert calls == []


def test_mpris_direct_dbus_action_denied_before_import(monkeypatch):
    import sys
    gi = MagicMock()
    monkeypatch.setitem(sys.modules, "gi", gi)
    ok, message = tools._mpris_dbus_control("play")
    assert not ok and "denied" in message.lower()
    assert gi.mock_calls == []


def test_media_helper_denies_before_api_or_callback(monkeypatch):
    calls = []
    monkeypatch.setattr(tools.api_actuators, "spotify_api_play", lambda *a, **kw: calls.append("api") or (True, "ok"))
    result = tools._open_media_play("spotify", "fixture", approval_cb=lambda *_: calls.append("approval") or True)
    assert result.startswith("Denied:")
    assert calls == []


def test_autoplay_helper_does_not_start_thread(monkeypatch):
    calls = []
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("CELINA_DRY_RUN", raising=False)
    monkeypatch.setattr(tools.threading, "Thread", lambda *a, **kw: calls.append("thread"))
    tools._kick_browser_media_play_async()
    assert calls == []


def test_read_only_media_status_can_still_use_fake_backend(monkeypatch):
    monkeypatch.setattr(tools, "_mpris_dbus_control", lambda act: (True, "Status: paused"))
    assert tools.control_media("status") == "Status: paused"
