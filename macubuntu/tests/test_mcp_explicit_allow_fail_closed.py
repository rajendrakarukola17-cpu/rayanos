"""Direct MCP dispatch must not treat a config allowlist as a broker grant.

All server configuration is temporary and dispatch is a test fake. These tests
are not evidence of process isolation or an authenticated production broker.
"""
import json

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import mcp_client


@pytest.mark.parametrize("callback", [None, lambda *_: True], ids=["none", "boolean-true"])
@pytest.mark.parametrize("tool", ["fixture_read", "fixture_mutation"])
def test_explicit_allow_does_not_bypass_unavailable_issuer(tmp_path, monkeypatch, callback, tool):
    cfg = tmp_path / "mcp-servers.json"
    cfg.write_text(json.dumps({"servers": {"fixture": {
        "enabled": True,
        "transport": "stdio",
        "command": ["never-run"],
        "explicit_auto_approve_tools": [tool],
    }}}), encoding="utf-8")
    manager = mcp_client.MCPManager(cfg_path=cfg)
    calls = []
    monkeypatch.setattr(manager, "_dispatch", lambda *args: (calls.append(args), None))

    result = manager.call_tool("fixture", tool, {"value": "test"}, approval_cb=callback)

    assert result.startswith("Denied:")
    assert calls == []
