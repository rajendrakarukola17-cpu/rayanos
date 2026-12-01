"""Gate 47: a raw callback must not start a computer-use mission."""

import pytest

pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import computer_use


def test_unbacked_callback_cannot_start_mission(monkeypatch, tmp_path):
    """No checkpoint, observation, planner or fake executor is reached."""
    calls = []
    monkeypatch.setattr(computer_use.automation, "clear_stop", lambda: None)
    monkeypatch.setattr(computer_use, "_save_checkpoint", lambda *a, **k: calls.append("checkpoint"))
    monkeypatch.setattr(computer_use.automation, "is_stop_requested", lambda: False)
    monkeypatch.setattr(computer_use.automation, "perceive_desktop", lambda **kw: ("fake", "fake"))
    monkeypatch.setattr(computer_use, "_query_planner", lambda *a, **k: ({"action": "done"}, None))
    monkeypatch.setattr(computer_use.config, "OPENROUTER_API_KEY", "")
    result = computer_use.autonomous_gui_task(
        "fixture", lambda *a: calls.append("executor"), max_steps=1,
        approval_cb=lambda *_: True, checkpoints_dir=tmp_path,
    )
    assert "denied" in result.lower()
    assert calls == []
    assert list(tmp_path.iterdir()) == []
