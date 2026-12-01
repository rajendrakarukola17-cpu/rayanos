"""Portal input methods fail closed until broker-owned dispatch is available."""

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import portal_input


@pytest.mark.parametrize("method,args", [
    ("click", (12, 23)),
    ("scroll", (1.0, 2.0)),
    ("drag", (1, 2, 3, 4)),
    ("press_evdev_sequence", (["30:1", "30:0"],)),
])
def test_direct_portal_input_denies_before_session(monkeypatch, method, args):
    """No portal session, D-Bus call, or synthetic input is attempted."""
    client = portal_input.RemoteDesktopPortalClient()
    calls = []
    monkeypatch.setattr(client, "ensure_session", lambda: calls.append("session") or (False, "fake"))
    result = getattr(client, method)(*args)
    assert not result.ok
    assert "denied" in result.message.lower()
    assert not result.portal_active
    assert calls == []
