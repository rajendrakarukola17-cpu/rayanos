"""Ensure a requested MCP sandbox is never silently dropped."""
import json

import pytest

from celina_pkg.autonomy import mcp_loader


def test_requested_sandbox_requires_bwrap(monkeypatch):
    monkeypatch.setattr(mcp_loader.shutil, "which", lambda _name: None)
    with pytest.raises(mcp_loader.MCPPolicyError, match="bubblewrap"):
        mcp_loader.build_sandboxed_stdio_cmd("fixture", {"command": "never-run"})


def test_server_start_never_spawns_raw_when_bwrap_missing(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"mcpServers": {"fixture": {"enabled": True, "command": "never-run"}}}))
    loader = mcp_loader.MCPLoader(config_path=cfg)
    monkeypatch.setattr(mcp_loader.shutil, "which", lambda _name: None)
    calls = []
    monkeypatch.setattr(mcp_loader.subprocess, "Popen", lambda *a, **kw: calls.append(a))
    with pytest.raises(mcp_loader.MCPPolicyError, match="bubblewrap"):
        loader.start_server("fixture")
    assert calls == []


def test_sandbox_opt_out_is_explicit(monkeypatch):
    monkeypatch.setattr(mcp_loader.shutil, "which", lambda _name: None)
    assert mcp_loader.build_sandboxed_stdio_cmd("fixture", {"command": "never-run"}, enable_sandbox=False) == ["never-run"]
