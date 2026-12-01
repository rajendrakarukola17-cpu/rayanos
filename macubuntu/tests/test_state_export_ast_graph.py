"""State export coverage for the active AST graph; temporary data only."""
import sqlite3
import tarfile

from celina_pkg import state_ops


def test_export_captures_active_ast_graph_including_committed_wal(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    cfg = tmp_path / "config"
    cfg.mkdir()
    path = base / "ast_graph.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("CREATE TABLE facts (value TEXT)")
        conn.execute("INSERT INTO facts VALUES ('committed in wal')")
        conn.commit()
        assert (base / "ast_graph.db-wal").exists()
        archive = tmp_path / "export.tar.gz"
        result = state_ops.export_state(archive, base_dir=base, config_dir=cfg)
        with tarfile.open(archive, "r:gz") as tar:
            assert "data/ast_graph.db" in tar.getnames()
            payload = tar.extractfile("data/ast_graph.db").read()
        extracted = tmp_path / "snapshot.db"
        extracted.write_bytes(payload)
        with sqlite3.connect(extracted) as snapshot:
            assert snapshot.execute("SELECT value FROM facts").fetchall() == [("committed in wal",)]
        dest = tmp_path / "uncreated"
        plan = state_ops.import_state(archive, dry_run=True, base_dir=dest, config_dir=tmp_path / "uncreated-config")
        assert plan["verified"] is True
        assert not dest.exists()
        assert result["file_count"] >= 1
    finally:
        conn.close()


def test_export_retains_legacy_ast_rag_database(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    cfg = tmp_path / "config"
    cfg.mkdir()
    with sqlite3.connect(base / "ast_rag.db") as conn:
        conn.execute("CREATE TABLE legacy (value TEXT)")
    archive = tmp_path / "export.tar.gz"
    state_ops.export_state(archive, base_dir=base, config_dir=cfg)
    with tarfile.open(archive, "r:gz") as tar:
        assert "data/ast_rag.db" in tar.getnames()
