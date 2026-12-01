"""No unbrokered freeze or desktop-setting changes; thaw recovery remains possible."""

import pytest

pytestmark = pytest.mark.fail_closed_boundary

from pathlib import Path

from celina_pkg import os_events, tools


def test_focus_change_denied_before_commands_or_state(monkeypatch, tmp_path):
    calls = []
    mgr = os_events.FocusModeManager(
        state_path=tmp_path / "focus.json",
        runner=lambda *_: calls.append("run"),
        which=lambda *_: calls.append("which") or "/fake",
    )
    monkeypatch.setattr(os_events.config, "atomic_write_private_text", lambda *_: calls.append("write"))
    result = mgr.set_mode("work")
    assert result.startswith("Denied:")
    assert calls == [] and not (tmp_path / "focus.json").exists()


def test_dynamic_theme_does_not_start_external_action():
    calls = []
    scheduler = os_events.DynamicThemeScheduler(
        runner=lambda *_: calls.append("run"), which=lambda *_: calls.append("which") or "/fake",
    )
    assert scheduler.apply_if_needed().startswith("Denied:")
    assert calls == [] and scheduler._last_scheme is None


def test_cgroup_freeze_denied_but_thaw_remains_available(tmp_path):
    cgroup = tmp_path / "fake-cgroup"
    cgroup.mkdir()
    freeze_file = cgroup / "cgroup.freeze"
    freeze_file.write_text("0\n")
    freezer = os_events.CgroupFreezer(cgroup_root=tmp_path)
    assert not freezer.set_frozen(cgroup, True)
    assert freeze_file.read_text() == "0\n"
    # A previously frozen synthetic cgroup can still be restored for safety.
    freeze_file.write_text("1\n")
    assert freezer.set_frozen(cgroup, False)
    assert freeze_file.read_text() == "0\n"


def test_direct_app_nap_denied_before_process_inspection_or_signal(monkeypatch, tmp_path):
    calls = []
    ctrl = tools.AppNapController(state_path=tmp_path / "state.json")
    ctrl._registered_atexit = True  # no process-exit handler in a fake-action test
    monkeypatch.setattr(ctrl, "_find_exact_user_pids", lambda *_: calls.append("find") or [(12345, "fixture", "1")])
    monkeypatch.setattr(tools.os, "kill", lambda *args: calls.append("kill"))
    monkeypatch.setattr(ctrl, "_save_state", lambda *_: calls.append("save"))
    result = ctrl.nap("fixture", active_window_app="other")
    assert result.startswith("Denied:")
    assert calls == [] and list(tmp_path.iterdir()) == []


def test_focus_status_remains_read_only(tmp_path):
    mgr = os_events.FocusModeManager(state_path=tmp_path / "absent.json")
    assert mgr.get_current() == "default"
