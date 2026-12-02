import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MACUBUNTU_DIR / "tools"))
import importlib.util

spec = importlib.util.spec_from_file_location(
    "migrate_memory_v45", MACUBUNTU_DIR / "tools/migrate-memory-v45.py"
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class TestMigrateMemoryIdempotent(unittest.TestCase):
    def test_migrate_twice_does_not_crash_or_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            src = t / "src.db"
            dst = t / "dst.db"
            conn = sqlite3.connect(str(src))
            # Match the real v4.4 `facts` schema (celina_pkg/memory.py): the
            # migration selects `confidence`, so a fixture without it is not a
            # v4.4 database and fails before the behaviour under test (#52).
            conn.execute(
                "CREATE TABLE facts (key TEXT PRIMARY KEY, value TEXT NOT NULL, "
                "updated_at REAL NOT NULL, confidence REAL NOT NULL DEFAULT 1.0)"
            )
            conn.execute(
                "INSERT INTO facts (key, value, updated_at, confidence) VALUES ('k1', 'v1', 1000.0, 0.9)"
            )
            conn.execute("CREATE TABLE custom_tbl (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO custom_tbl (id, name) VALUES (1, 'alpha')")
            conn.execute("CREATE VIRTUAL TABLE compiled_knowledge_fts USING fts5(content)")
            conn.execute("INSERT INTO compiled_knowledge_fts (content) VALUES ('fts-entry')")
            conn.commit()
            conn.close()

            # The parameter is keyword-only and named `dst_db`; this test was
            # written against an earlier draft that called it `dst` (#52).
            mod.migrate_memory_db(src, dst_db=dst, dry_run=False)
            mod.migrate_memory_db(src, dst_db=dst, dry_run=False)

            dconn = sqlite3.connect(str(dst))
            custom_count = dconn.execute("SELECT COUNT(*) FROM custom_tbl").fetchone()[0]
            dconn.close()
            self.assertEqual(custom_count, 1)


if __name__ == "__main__":
    unittest.main()
