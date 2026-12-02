"""Issue #37: migrate-memory-v45.py must be idempotent on a repeated in-place run.

Two defects, and the second only became visible once the first was fixed:

1. The DDL was guarded with `ddl.replace("CREATE TABLE", "CREATE TABLE IF
   NOT EXISTS", 1)`, which misses `CREATE VIRTUAL TABLE` (FTS5). The migration
   copies unrecognized tables verbatim, and an FTS5 table is exactly that shape,
   so the second run died with "table ..._fts already exists".

2. Fixing (1) let the run *succeed* while silently duplicating rows. The copy is
   INSERT OR REPLACE keyed on rowid, but `SELECT *` on an FTS5 table returns no
   rowid, so every run inserted fresh rowids: 2 rows became 4. A migration that
   quietly doubles user data is worse than one that crashes loudly, which is why
   this test asserts row *counts*, not just absence of an exception.

Note the API: `migrate_memory_db(src, *, dst_db=None, ...)` takes the destination
as keyword-only and defaults it to src (in-place). Passing it positionally is what
made main's `test_migrate_memory_idempotent.py` fail with TypeError (#52).
"""

import importlib.util
import sqlite3
from pathlib import Path

import pytest

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
TOOL = MACUBUNTU_DIR / "tools" / "migrate-memory-v45.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("migrate_memory_v45_under_test", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _make_db(path: Path, *, with_fts: bool = True) -> None:
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE compiled_knowledge (id INTEGER PRIMARY KEY, k TEXT)")
    c.execute("INSERT INTO compiled_knowledge (k) VALUES ('hello')")
    if with_fts:
        c.execute("CREATE VIRTUAL TABLE compiled_knowledge_fts USING fts5(k)")
        c.execute("CREATE VIRTUAL TABLE standalone_fts USING fts5(k)")
        c.execute("INSERT INTO standalone_fts (k) VALUES ('hello world')")
    c.commit()
    c.close()


def _count(db: Path, table: str) -> int:
    c = sqlite3.connect(db)
    try:
        return int(c.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    finally:
        c.close()


def test_fts_table_does_not_crash_the_second_run(mod, tmp_path):
    db = tmp_path / "memory.db"
    _make_db(db)
    mod.migrate_memory_db(db, dry_run=False, backup=False)  # first run
    mod.migrate_memory_db(db, dry_run=False, backup=False)  # this used to raise


def test_in_place_run_is_stable_across_three_runs(mod, tmp_path):
    db = tmp_path / "memory.db"
    _make_db(db)
    counts = []
    for _ in range(3):
        mod.migrate_memory_db(db, dry_run=False, backup=False)
        counts.append((_count(db, "compiled_knowledge"), _count(db, "standalone_fts")))
    assert counts[0] == counts[1] == counts[2], f"row counts drift across runs: {counts}"


def test_rows_are_not_duplicated(mod, tmp_path):
    db = tmp_path / "memory.db"
    _make_db(db)
    before_ck = _count(db, "compiled_knowledge")
    before_fts = _count(db, "standalone_fts")
    for _ in range(3):
        mod.migrate_memory_db(db, dry_run=False, backup=False)
    assert _count(db, "compiled_knowledge") == before_ck
    assert _count(db, "standalone_fts") == before_fts, (
        "unrecognized (FTS) table doubled; INSERT OR REPLACE cannot dedupe when "
        "the rowid is not part of the SELECT"
    )


def test_separate_destination_still_copies_unrecognized_tables(mod, tmp_path):
    """The idempotency guard must not stop a real copy into a fresh database."""
    src = tmp_path / "src.db"
    c = sqlite3.connect(src)
    c.execute("CREATE TABLE skills (name TEXT PRIMARY KEY)")
    c.executemany("INSERT INTO skills VALUES (?)", [("s1",), ("s2",)])
    c.commit()
    c.close()

    dst = tmp_path / "dst.db"
    summary = mod.migrate_memory_db(src, dst_db=dst, dry_run=False, backup=False)
    assert "skills" in summary["unrecognized_tables_copied"]
    assert _count(dst, "skills") == 2


def test_dry_run_still_writes_nothing(mod, tmp_path):
    db = tmp_path / "memory.db"
    _make_db(db)
    before = db.read_bytes()
    mod.migrate_memory_db(db, dry_run=True, backup=False)
    assert db.read_bytes() == before


# ---------------------------------------------------------------------------
# Regressions found while clearing the ops-layer gate (#66). Each of these
# crashed or corrupted data on main; none had a test.
# ---------------------------------------------------------------------------


def test_fts_shadow_tables_are_not_copied_verbatim(mod, tmp_path):
    """An FTS5 table owns hidden shadow tables; copying them corrupts the index.

    SQLite exposes `x_fts_config`, `x_fts_content`, ... as ordinary type='table'
    rows, so the verbatim copy treated them as user data. They must be derived
    from the virtual table, never transported.
    """
    src = tmp_path / "src.db"
    c = sqlite3.connect(src)
    c.execute("CREATE VIRTUAL TABLE standalone_fts USING fts5(content)")
    c.execute("INSERT INTO standalone_fts(content) VALUES ('entry')")
    c.commit()
    c.close()

    dst = tmp_path / "dst.db"
    summary = mod.migrate_memory_db(src, dst_db=dst, dry_run=False, backup=False)

    assert summary["unrecognized_tables_copied"] == ["standalone_fts"]
    # The shadow tables must have been recreated by fts5, not copied from src.
    d = sqlite3.connect(dst)
    names = {r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    d.close()
    assert "standalone_fts_config" in names, "fts5 did not rebuild its shadow tables"


def test_destination_schema_conflict_is_reported_not_fatal(mod, tmp_path):
    """A source table whose columns do not fit the v4.5 destination must be
    reported, not allowed to abort a migration that has already written rows.

    v4.4 had `compiled_knowledge_fts(content)`; v4.5 creates the same name as
    fts5(ck_id, query_pattern, verified_answer). CREATE ... IF NOT EXISTS keeps
    the destination shape, so the INSERT raised "no column named content" and
    killed the whole run after partial writes.
    """
    src = tmp_path / "src.db"
    c = sqlite3.connect(src)
    c.execute(
        "CREATE TABLE facts (key TEXT PRIMARY KEY, value TEXT NOT NULL, "
        "updated_at REAL NOT NULL, confidence REAL NOT NULL DEFAULT 1.0)"
    )
    c.execute("INSERT INTO facts VALUES ('k1', 'v1', 1000.0, 0.9)")
    c.execute("CREATE VIRTUAL TABLE compiled_knowledge_fts USING fts5(content)")
    c.execute("INSERT INTO compiled_knowledge_fts(content) VALUES ('old')")
    c.commit()
    c.close()

    dst = tmp_path / "dst.db"
    summary = mod.migrate_memory_db(src, dst_db=dst, dry_run=False, backup=False)

    # The incompatible table is named, not silently dropped and not fatal.
    skipped = summary.get("unrecognized_tables_skipped_incompatible") or []
    assert "compiled_knowledge_fts" in skipped
    # The migration still completed its real work.
    assert summary["facts_migrated"] == 1


def test_regex_module_is_imported_where_it_is_used():
    """`re.sub` was used in the DDL guard with no `import re`, so every run with
    an unrecognized table died with NameError *after* partial writes."""
    import ast

    tree = ast.parse((MACUBUNTU_DIR / "tools" / "migrate-memory-v45.py").read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    used = {
        node.value.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
    }
    assert "re" in imported, "tools/migrate-memory-v45.py uses re.* but never imports re"
    assert "re" in used
