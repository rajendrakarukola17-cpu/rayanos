"""Gate 47: direct media helpers cannot bypass the broker guard."""

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import gear0_media


@pytest.mark.parametrize("name", [
    "media_play", "media_pause", "media_next", "media_previous",
    "media_volume_up", "media_volume_down",
])
def test_media_helpers_fail_closed_before_discovery_or_execution(monkeypatch, name):
    """Even direct calls cannot discover or run actuator commands."""
    calls = []
    monkeypatch.setattr(gear0_media.shutil, "which", lambda *_: calls.append("which") or "/fake/tool")
    monkeypatch.setattr(gear0_media.subprocess, "run", lambda *a, **kw: calls.append("run"))
    result = getattr(gear0_media, name)()
    assert "denied" in result.lower()
    assert not calls
