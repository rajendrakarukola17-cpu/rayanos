"""No desktop bus or screenshots are used in these regressions."""
import asyncio
from celina_pkg.tools import visual_intelligence


def _visual_intelligence():
    return visual_intelligence


def test_missing_dbus_does_not_approve(monkeypatch):
    visual = _visual_intelligence()
    monkeypatch.setattr(visual, "HAS_DBUS_FAST", False)
    assert asyncio.run(visual.request_island_approval("title", "summary", "action")) is False


def test_missing_dbus_does_not_report_execution(monkeypatch, tmp_path):
    visual = _visual_intelligence()
    screenshot = tmp_path / "fake.png"
    screenshot.write_bytes(b"fake")

    async def fake_capture(*, interactive):
        return screenshot

    monkeypatch.setattr(visual, "capture_portal_screenshot", fake_capture)
    monkeypatch.setattr(visual, "HAS_DBUS_FAST", False)
    monkeypatch.setattr(visual, "HAS_VISION_TOOLS", False)
    result = asyncio.run(visual.run_visual_intelligence())
    assert result == {"status": "dismissed"}
    assert not screenshot.exists()
