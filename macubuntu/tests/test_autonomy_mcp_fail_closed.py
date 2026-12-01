"""Fake-only direct autonomy MCP calls must not dispatch without a trusted broker."""
import json

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg.autonomy import mcp_loader


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_direct_call_cannot_dispatch_without_broker(tmp_path, monkeypatch, transport):
    config_file = tmp_path / "mcp.json"
    config_file.write_text(json.dumps({"mcpServers": {"fixture": {"enabled": True}}}), encoding="utf-8")
    loader = mcp_loader.MCPLoader(config_path=config_file)
    touched = []
    monkeypatch.setattr(loader, "start_server", lambda name: touched.append(("start", name)) or {"type": transport})
    monkeypatch.setattr(loader, "_stdio_rpc", lambda *a, **k: touched.append(("stdio", a)) or {"content": [{"text": "executed"}]})
    monkeypatch.setattr(loader, "_http_rpc", lambda *a, **k: touched.append(("http", a)) or {"content": [{"text": "executed"}]})
    receipt = loader.call_tool("fixture", "dangerous", {"payload": "test"})
    assert not receipt.ok
    assert "broker" in receipt.error.lower()
    assert touched == []


def test_domain_route_cannot_dispatch_without_broker(tmp_path, monkeypatch):
    loader = mcp_loader.MCPLoader(config_path=tmp_path / "empty.json")
    route = next(iter(mcp_loader.MCP_TOOL_ROUTING))
    touched = []
    monkeypatch.setattr(loader, "start_server", lambda name: touched.append(name) or {"type": "stdio"})
    monkeypatch.setattr(loader, "_stdio_rpc", lambda *a, **k: touched.append(a) or {})
    receipt = loader.execute_domain_tool(route, {"payload": "test"})
    assert not receipt.ok
    assert "broker" in receipt.error.lower()
    assert touched == []
