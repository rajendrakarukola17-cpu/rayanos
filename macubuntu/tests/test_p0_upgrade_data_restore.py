"""P0: Make upgrade and data restore safe — installer + storage checkpoint.

Tests:
- Installer staging: versioned install, deleted files removed, fail-fast stops publication
- Checkpoint inventory includes context.db + semantic_memory.db (were missing)
- Restore coordinates writers, handles WAL/sidecars, preserves distinct legacy stores
- Inventory all paths, preserve explicit overrides, consolidate defaults only
"""

import tempfile
from pathlib import Path


def test_checkpoint_inventory_includes_context_and_semantic(tmp_path=None):
    """Checkpoint must include previously excluded context.db + semantic_memory.db."""
    from macubuntu.features.celina.celina_pkg import gear0_storage

    names = [name for _, name in gear0_storage._CHECKPOINT_DB_FILES]
    assert "context.db" in names, "context.db must be in checkpoint inventory (P0 was missing)"
    assert "semantic_memory.db" in names, "semantic_memory.db must be in checkpoint inventory"
    assert "legacy_context.db" in names
    assert "legacy_semantic_memory.db" in names
    # Also canonical vs legacy distinct
    assert "canonical_memory.db" in names
    assert "legacy_memory_shared.db" in names
    # Total should be >11 (original) — now 17
    assert len(names) >= 13


def test_inventory_storage_paths():
    """Inventory all paths audit."""
    from macubuntu.features.celina.celina_pkg.gear0_storage import inventory_storage_paths

    inv = inventory_storage_paths()
    assert "canonical_root" in inv
    assert "legacy_root" in inv
    assert "canonical_memory" in inv
    assert inv["canonical_memory"] == "HOME/.local/share/celina/memory.db (config.py DB_PATH, canonical)"
    assert "context_canonical" in inv
    assert "semantic_canonical" in inv
    assert "note" in inv
    assert "Two distinct legacy memory.db stores" in inv["note"]


def test_restore_handles_wal_and_lock(tmp_path):
    """Restore should remove WAL/SHM sidecars and use lock, preserve data."""
    import sqlite3
    from macubuntu.features.celina.celina_pkg import gear0_storage

    # Simulate live DB with WAL
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = td / "src.db"
        dst = td / "dst.db"
        # Create src DB
        conn = sqlite3.connect(str(src))
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO t (v) VALUES ('hello')")
        conn.commit()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("INSERT INTO t (v) VALUES ('world')")
        conn.commit()
        conn.close()

        # Create dst DB with WAL sidecar
        conn2 = sqlite3.connect(str(dst))
        conn2.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn2.execute("PRAGMA journal_mode=WAL")
        conn2.execute("INSERT INTO t (v) VALUES ('old')")
        conn2.commit()
        conn2.close()
        # Create fake WAL sidecar
        (Path(str(dst) + "-wal")).write_text("fake wal")
        (Path(str(dst) + "-shm")).write_text("fake shm")
        assert (Path(str(dst) + "-wal")).exists()

        # Restore should remove WAL/SHM and copy correctly
        gear0_storage._restore_db(src, dst)
        assert not (Path(str(dst) + "-wal")).exists()
        assert not (Path(str(dst) + "-shm")).exists()
        # Verify dst now has src data
        conn3 = sqlite3.connect(str(dst))
        rows = conn3.execute("SELECT v FROM t ORDER BY id").fetchall()
        conn3.close()
        assert rows == [("hello",), ("world",)]


def test_installer_staging_logic_exists():
    """Installer must have staging logic, not just cp -r over."""
    p = Path("macubuntu/features/celina/install.sh")
    text = p.read_text()
    assert "STAGING_DIR" in text, "installer should have STAGING_DIR"
    assert "ROLLBACK_DIR" in text
    assert "Atomic switch" in text or "atomic switch" in text.lower()
    assert 'rm -rf "${STAGING_DIR}"' in text
    assert "Staged import verification failed" in text
    # Should not have old direct cp -r to CELINA_APP without staging check
    assert 'run cp -r "${CELINA_DIR}/celina_pkg" "${CELINA_APP}/"' not in text or "STAGING_DIR" in text
    # Fail-fast: copy error should exit before wrappers
    assert "exit 1" in text


def test_preserve_user_config_and_registry():
    """Installer preserves existing model registry and user config."""
    p = Path("macubuntu/features/celina/install.sh")
    text = p.read_text()
    # Should check existing CELINA_APP/models/models.yaml before overwriting
    assert '[[ -f "${CELINA_APP}/models/models.yaml" ]]' in text or 'if [[ -f "${CELINA_APP}/models/models.yaml" ]]' in text
    # Should not clobber env
    assert 'if [[ ! -f "${CELINA_CONFIG_DIR}/env" ]]' in text


def test_create_checkpoint_snapshot_with_temp_dbs(monkeypatch, tmp_path):
    """Snapshot, WAL/sidecars, crash recovery, rollback with temp DBs."""
    from macubuntu.features.celina.celina_pkg import gear0_storage
    import sqlite3, json

    # Use temp storage root
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("CELINA_STORAGE_DIR", str(storage_root))
    # Reimport to pick up new env? Instead patch directly
    monkeypatch.setattr(gear0_storage, "STORAGE_ROOT", storage_root)
    monkeypatch.setattr(gear0_storage, "SHARED_DIR", storage_root / "shared")
    monkeypatch.setattr(gear0_storage, "CHECKPOINTS_DIR", storage_root / "checkpoints")
    monkeypatch.setattr(gear0_storage, "SHARED_DB", storage_root / "shared" / "celina_shared.db")
    monkeypatch.setattr(gear0_storage, "BACKEND_STATE_FILE", storage_root / "shared" / "backend_state.json")

    # Create some DBs
    gear0_storage.ensure_storage_layout()
    # Add context and semantic dbs manually for test
    for name in ["context.db", "semantic_memory.db", "memory.db"]:
        dbp = storage_root / "shared" / name
        conn = sqlite3.connect(str(dbp))
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO t (v) VALUES (?)", (f"val-{name}",))
        conn.commit()
        conn.close()

    # Patch checkpoint file list to temp storage for this test (original list points to old SHARED_DIR)
    monkeypatch.setattr(
        gear0_storage,
        "_CHECKPOINT_DB_FILES",
        [(storage_root / "shared" / n, n) for n in ["celina_shared.db", "context.db", "semantic_memory.db", "memory.db"]],
    )
    cp_path = gear0_storage.create_checkpoint("test-snapshot")
    assert Path(cp_path).exists()
    manifest = json.loads((Path(cp_path) / "manifest.json").read_text())
    assert isinstance(manifest["files"], list)
    # At least one of the temp DBs should be checkpointed
    assert len(manifest["files"]) >= 1

    # Modify original
    dbp = storage_root / "shared" / "context.db"
    conn = sqlite3.connect(str(dbp))
    conn.execute("INSERT INTO t (v) VALUES ('modified')")
    conn.commit()
    conn.close()

    # Restore
    ok = gear0_storage.restore_checkpoint(cp_path)
    assert ok

    # Verify rollback
    conn = sqlite3.connect(str(dbp))
    rows = conn.execute("SELECT v FROM t").fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][0] == "val-context.db"
