"""WP6: registry-launcher provenance — uvx/npx must be exactly pinned,
sha256-verified, and never fall through to an unverified registry download."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import mcp_client  # noqa: E402
from celina_pkg.autonomy import mcp_loader  # noqa: E402

GOOD_SHA = "sha256:" + "a" * 64


def _cfg(tmp_path, servers, section="mcpServers"):
    cfg = tmp_path / "mcp-servers.json"
    cfg.write_text(json.dumps({section: servers}), encoding="utf-8")
    return cfg


# ------------------------------------------------------------------ policy ----


@pytest.mark.parametrize("spec", [
    {"command": "npx", "args": ["-y", "some-pkg"]},
    {"command": "npx", "args": ["-y", "some-pkg@latest"], "integrity": GOOD_SHA},
    {"command": "uvx", "args": ["--from", "some-pkg", "some-pkg"], "integrity": GOOD_SHA},
    {"command": ["npx", "-y", "some-pkg@1.2.3"]},  # no integrity at all
    {"command": ["uvx", "--from", "some-pkg==1.2.3", "some-pkg"], "integrity": "sha256:short"},
])
def test_policy_rejects_unpinned_or_unhashed_registry_launcher(spec):
    with pytest.raises(mcp_loader.MCPPolicyError):
        mcp_loader.validate_server_policy("srv", spec)


@pytest.mark.parametrize("spec", [
    {"command": "npx", "args": ["-y", "@scope/some-pkg@1.2.3"], "integrity": GOOD_SHA},
    {"command": ["uvx", "--from", "some-pkg==1.2.3", "some-pkg"], "integrity": GOOD_SHA},
    {"command": "computer-use-linux", "args": ["mcp"]},  # local binary: no registry pin needed
])
def test_policy_accepts_pinned_launcher_and_local_binary(spec):
    mcp_loader.validate_server_policy("srv", spec)


# ------------------------------------------------------- loader spawn path ----


def test_loader_never_spawns_unverified_npx(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, {
        "srv": {"enabled": True, "command": "npx",
                "args": ["-y", "some-pkg@1.2.3"], "integrity": GOOD_SHA}
    })
    loader = mcp_loader.MCPLoader(config_path=cfg)
    monkeypatch.setattr(mcp_loader.shutil, "which", lambda _n: "/usr/bin/bwrap")
    monkeypatch.setattr(mcp_loader, "resolve_cached_npx_command", lambda *a: None)
    spawned = []
    monkeypatch.setattr(mcp_loader.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    with pytest.raises(mcp_loader.MCPPolicyError, match="hash-verified"):
        loader.start_server("srv")
    assert spawned == []


def test_loader_never_spawns_unverified_uvx(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, {
        "srv": {"enabled": True, "command": "uvx",
                "args": ["--from", "some-pkg==1.2.3", "some-pkg"], "integrity": GOOD_SHA}
    })
    loader = mcp_loader.MCPLoader(config_path=cfg)
    monkeypatch.setattr(mcp_loader.shutil, "which", lambda _n: "/usr/bin/bwrap")
    monkeypatch.setattr(mcp_loader, "resolve_cached_uvx_command", lambda *a: None)
    spawned = []
    monkeypatch.setattr(mcp_loader.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    with pytest.raises(mcp_loader.MCPPolicyError, match="hash-verified"):
        loader.start_server("srv")
    assert spawned == []


# ------------------------------------------------------ manager spawn path ----


def test_manager_never_spawns_unverified_npx(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, {
        "srv": {"enabled": True, "transport": "stdio",
                "command": ["npx", "-y", "some-pkg@1.2.3"], "integrity": GOOD_SHA}
    }, section="servers")
    mgr = mcp_client.MCPManager(cfg_path=cfg)
    spawned = []
    monkeypatch.setattr(mcp_client.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    monkeypatch.setattr(mcp_client.shutil, "which", lambda _n: "/usr/bin/npx")
    monkeypatch.setattr(mcp_loader, "resolve_cached_npx_command", lambda *a: None)
    res = mgr._dispatch("srv", "tools/list", {})
    assert res[1] is not None and "hash-verified" in res[1]
    assert spawned == []


def test_resolve_registry_launcher_passthrough_for_local_binary():
    argv = ["computer-use-linux", "mcp"]
    assert mcp_loader.resolve_registry_launcher_command(argv, None) == argv


def test_resolve_registry_launcher_unpinned_returns_none():
    assert mcp_loader.resolve_registry_launcher_command(["npx", "-y", "pkg"], GOOD_SHA) is None
