"""Pre-Agent-3 LFS scaffolding (add-only): .gitattributes, populate_models.sh,
download_models --all/--verify-sha, backend_status telemetry visibility."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "macubuntu" / "features" / "celina"))

from celina_pkg import download_models, telemetry  # noqa: E402
from celina_pkg import __main__ as celina_main  # noqa: E402


def test_gitattributes_declares_lfs_filters():
    lines = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "*.gguf filter=lfs diff=lfs merge=lfs -text" in lines
    assert "*.onnx filter=lfs diff=lfs merge=lfs -text" in lines
    assert "*.safetensors filter=lfs diff=lfs merge=lfs -text" in lines


def test_no_model_binaries_committed():
    models_dir = REPO_ROOT / "models"
    committed = [
        p.name
        for p in models_dir.iterdir()
        if p.suffix in {".gguf", ".onnx", ".safetensors"}
    ] if models_dir.exists() else []
    assert committed == []


def test_populate_models_script():
    script = REPO_ROOT / "populate_models.sh"
    assert script.exists()
    assert script.stat().st_mode & stat.S_IXUSR
    text = script.read_text(encoding="utf-8")
    assert "celina_pkg.download_models --all --verify-sha" in text
    assert "networked host" in text


def test_download_models_verify_sha_aborts_on_mismatch(tmp_path, monkeypatch):
    target = tmp_path / "bekko-embedding-a8m.onnx"
    target.write_bytes(b"not the real model")
    monkeypatch.setitem(
        download_models.MANIFEST,
        "bekko-embedding-a8m.onnx",
        ("example/repo", "bekko-embedding-a8m.onnx", "0" * 64, 123),
    )
    rc = download_models.download_all(tmp_path, verify_sha=True)
    assert rc == 1


def test_download_models_cli_flags_parse(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        download_models,
        "download_all",
        lambda models_dir, verify_sha=False, allow_unpinned=False, only=None: seen.update(
            verify_sha=verify_sha, allow_unpinned=allow_unpinned, only=only
        )
        or 0,
    )
    rc = download_models.main(["--all", "--verify-sha", "--models-dir", "/tmp/x"])
    assert rc == 0
    assert seen["verify_sha"] is True
    assert seen["allow_unpinned"] is False


def test_backend_status_event_is_recorded(tmp_path):
    db = tmp_path / "request_log.db"
    telemetry.log_event(
        "backend_status",
        {"gear0": {"embed": "fallback", "route": "fallback"}, "frozen": False},
        db_path=db,
    )
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            "SELECT event_type, payload_json FROM gear0_events"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    assert rows[0][0] == "backend_status"
    payload = json.loads(rows[0][1])
    assert payload["frozen"] is False
    assert set(payload["gear0"].values()) <= {"real", "fallback"}


def test_startup_backend_status_hook_writes_event(tmp_path, monkeypatch):
    db = tmp_path / "request_log.db"
    monkeypatch.setattr(
        telemetry, "_default_request_log_db", lambda: db
    )
    celina_main._log_backend_status()
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            "SELECT payload_json FROM gear0_events WHERE event_type='backend_status'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    gear0_status = json.loads(rows[0][0])["gear0"]
    assert set(gear0_status) == {"embed", "rerank", "extract", "route"}
    assert set(gear0_status.values()) <= {"real", "fallback"}
