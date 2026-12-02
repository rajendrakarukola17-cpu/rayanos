"""Direct everyday-agent actuation is unavailable without a trusted broker."""

from unittest.mock import MagicMock

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import everyday_agents as ea


@pytest.mark.parametrize("entry,args", [
    ("add_todo", ("fixture",)),
    ("complete_todo", ("1",)),
    ("add_note", ("fixture",)),
    ("set_desktop_theme", ("dark",)),
    ("set_night_light", (True,)),
    ("set_dnd_mode", (True,)),
    ("run_daily_routine", ("good_morning",)),
    ("run_daily_routine", ("good_night",)),
    ("run_daily_routine", ("study_mode",)),
    ("run_daily_routine", ("chill_mode",)),
    ("teach_custom_skill", ("hello", "open browser")),
    ("remember_user_fact", ("a plain fact",)),
    ("remember_user_fact", ("my favorite music app is spotify",)),
])
def test_direct_actuators_deny_without_touching_state(monkeypatch, tmp_path, entry, args):
    calls = []
    fake_db = MagicMock()
    monkeypatch.setattr(ea.memory, "get_db", lambda: calls.append("db"))
    monkeypatch.setattr(ea, "_load_notes_store", lambda *a: calls.append("notes") or {"notes": [], "todos": []})
    monkeypatch.setattr(ea.config, "atomic_write_private_text", lambda *a: calls.append("write"))
    monkeypatch.setattr(ea.shutil, "which", lambda *a: calls.append("which") or "/fake")
    monkeypatch.setattr(ea.command_runner, "run_command", lambda *a, **kw: calls.append("run"))
    for name in ("set_focus_mode",):
        monkeypatch.setattr(ea.os_events, name, lambda *a, **kw: calls.append("focus"))
    for name in ("set_brightness", "set_volume", "control_media", "get_system_stats"):
        monkeypatch.setattr(ea.tools, name, lambda *a, **kw: calls.append("tool") or "fake")
    kwargs = {"db": fake_db} if entry in {"teach_custom_skill", "remember_user_fact"} else {}
    if entry in {"add_todo", "complete_todo", "add_note"}:
        kwargs["base_dir"] = tmp_path
    assert "denied" in getattr(ea, entry)(*args, **kwargs).lower()
    assert calls == []
    assert fake_db.mock_calls == []
    assert list(tmp_path.iterdir()) == []


def test_private_note_store_denies_direct_write(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ea.config, "atomic_write_private_text", lambda *a: calls.append("write"))
    with pytest.raises(PermissionError, match="broker"):
        ea._save_notes_store({"notes": [], "todos": []}, tmp_path)
    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_direct_download_organizer_denies_before_planning_or_callback(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ea, "_plan_downloads_organization", lambda *_: calls.append("plan") or [])
    result = ea.organize_downloads(downloads_dir=tmp_path, approval_cb=lambda *_: calls.append("callback") or True)
    assert "denied" in result.lower()
    assert calls == []


def test_direct_reveal_denies_before_search_or_launch(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ea.os, "walk", lambda *_: calls.append("walk") or [])
    monkeypatch.setattr(ea.tools, "launch_detached", lambda *_: calls.append("launch"))
    result = ea.locate_files_smart("fixture", base_dir=tmp_path, reveal_first=True)
    assert "denied" in result.lower()
    assert calls == []


def test_dry_runs_are_retained_without_touching_state(tmp_path, monkeypatch):
    monkeypatch.setattr(ea, "_load_notes_store", lambda *_: (_ for _ in ()).throw(AssertionError("notes read")))
    assert "Dry-Run" in ea.add_todo("fixture", base_dir=tmp_path, dry_run=True)
    assert "Dry-Run" in ea.add_note("fixture", base_dir=tmp_path, dry_run=True)
    assert "Dry-Run" in ea.set_desktop_theme("dark", dry_run=True)
    assert "Dry-Run" in ea.teach_custom_skill("hello", "open browser", dry_run=True)
    assert "Dry-Run" in ea.remember_user_fact("a fact", dry_run=True)
    assert "Dry-Run" in ea.run_daily_routine("good_night", dry_run=True)
