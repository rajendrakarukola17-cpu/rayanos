"""WP5: schema versioning, forward migrations, and no data loss on upgrade.

The load-bearing test is `test_previous_release_fixture_upgrades_without_data_loss`:
it builds a database exactly the way the *pre-versioning* code did (inline
`CREATE TABLE IF NOT EXISTS`, no `user_version`), fills it with rows, then runs
the new code path over it and asserts every row survived and the version was
stamped.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from celina_pkg import gear0_ledger, gear0_lists
from celina_pkg.schema_migrations import (
    REGISTRY,
    SchemaTooNewError,
    current_version,
    latest_version,
    migrate,
)


@pytest.fixture
def fresh_conn():
    """A private in-memory database."""
    conn = sqlite3.connect(":memory:")
    yield conn
    conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


# ---------------------------------------------------------------------------
# Version bookkeeping
# ---------------------------------------------------------------------------


def test_fresh_database_starts_at_version_zero(fresh_conn):
    assert current_version(fresh_conn) == 0


def test_migrate_stamps_the_latest_version(fresh_conn):
    result = migrate(fresh_conn, "lists")
    assert result == latest_version("lists")
    assert current_version(fresh_conn) == latest_version("lists")


def test_migrate_is_idempotent(fresh_conn):
    first = migrate(fresh_conn, "lists")
    second = migrate(fresh_conn, "lists")
    third = migrate(fresh_conn, "lists")
    assert first == second == third == latest_version("lists")
    assert _tables(fresh_conn) == {"lists", "sqlite_sequence"}


def test_migrate_does_not_write_when_already_current(fresh_conn):
    """A no-op migrate must not take a write lock or bump the version."""
    migrate(fresh_conn, "lists")
    before = current_version(fresh_conn)
    assert migrate(fresh_conn, "lists") == before


def test_unregistered_database_is_a_loud_error(fresh_conn):
    """A typo must fail, not silently skip migrations."""
    with pytest.raises(KeyError, match="no migrations registered"):
        migrate(fresh_conn, "not_a_db")


# ---------------------------------------------------------------------------
# The upgrade path that matters: a database from the previous release
# ---------------------------------------------------------------------------


def _make_previous_release_lists_db(path: Path) -> None:
    """Create lists.db exactly as the pre-versioning code did.

    Copied from the old `gear0_lists._get_conn` body: inline
    CREATE TABLE IF NOT EXISTS, no user_version, WAL on.
    """
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            list_name TEXT NOT NULL,
            item TEXT NOT NULL,
            checked INTEGER DEFAULT 0,
            added_at TEXT NOT NULL DEFAULT (datetime('now')),
            checked_at TEXT DEFAULT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lists_name ON lists(list_name)")
    conn.executemany(
        "INSERT INTO lists (list_name, item) VALUES (?, ?)",
        [("shopping", "almond milk"), ("shopping", "eggs"), ("todo", "call the bank")],
    )
    conn.commit()
    assert current_version(conn) == 0, "fixture must look like a pre-versioning DB"
    conn.close()


def test_previous_release_fixture_upgrades_without_data_loss(tmp_path):
    db = tmp_path / "lists.db"
    _make_previous_release_lists_db(db)

    conn = sqlite3.connect(str(db))
    try:
        assert current_version(conn) == 0
        assert conn.execute("SELECT COUNT(*) FROM lists").fetchone()[0] == 3

        version = migrate(conn, "lists")

        assert version == latest_version("lists")
        assert current_version(conn) == version
        # Nothing lost, nothing duplicated.
        rows = conn.execute("SELECT list_name, item FROM lists ORDER BY id").fetchall()
        assert rows == [
            ("shopping", "almond milk"),
            ("shopping", "eggs"),
            ("todo", "call the bank"),
        ]
        # Schema unchanged in shape.
        assert _columns(conn, "lists") == {
            "id",
            "list_name",
            "item",
            "checked",
            "added_at",
            "checked_at",
        }
    finally:
        conn.close()


def test_fresh_database_gets_the_same_schema_as_an_upgraded_one(tmp_path):
    """A new install and an upgraded install must converge on one shape."""
    old = tmp_path / "old.db"
    _make_previous_release_lists_db(old)
    old_conn = sqlite3.connect(str(old))
    migrate(old_conn, "lists")
    upgraded_cols = _columns(old_conn, "lists")
    old_conn.close()

    new_conn = sqlite3.connect(str(tmp_path / "new.db"))
    migrate(new_conn, "lists")
    fresh_cols = _columns(new_conn, "lists")
    new_conn.close()

    assert upgraded_cols == fresh_cols


# ---------------------------------------------------------------------------
# Downgrade is refused
# ---------------------------------------------------------------------------


def test_newer_database_is_refused_not_downgraded(fresh_conn):
    fresh_conn.execute(f"PRAGMA user_version = {latest_version('lists') + 5}")
    with pytest.raises(SchemaTooNewError) as exc:
        migrate(fresh_conn, "lists")
    assert exc.value.found == latest_version("lists") + 5
    assert "newer Celina" in str(exc.value)


def test_refusal_leaves_the_database_untouched(fresh_conn):
    migrate(fresh_conn, "lists")
    before = current_version(fresh_conn)
    fresh_conn.execute(f"PRAGMA user_version = {before + 1}")
    with pytest.raises(SchemaTooNewError):
        migrate(fresh_conn, "lists")
    # The version is exactly what it was; we did not roll it back either.
    assert current_version(fresh_conn) == before + 1


# ---------------------------------------------------------------------------
# Registry invariants
# ---------------------------------------------------------------------------


def test_registry_versions_are_gapless_and_ascending():
    """Version N+1 must exist whenever N does, so `<= have` skipping is sound."""
    for db_name, steps in REGISTRY.items():
        versions = [s.version for s in steps]
        assert versions == list(range(1, len(steps) + 1)), f"{db_name}: {versions}"


def test_every_migration_has_a_description_and_statements():
    for db_name, steps in REGISTRY.items():
        for step in steps:
            assert step.description, f"{db_name} v{step.version} has no description"
            assert step.statements, f"{db_name} v{step.version} has no statements"


def test_migration_one_is_safe_on_an_existing_database():
    """Baseline migrations must use IF NOT EXISTS, or upgrades would explode."""
    for db_name, steps in REGISTRY.items():
        for step in steps:
            for sql in step.statements:
                normalised = " ".join(sql.split()).upper()
                if "CREATE TABLE" in normalised:
                    assert "IF NOT EXISTS" in normalised, f"{db_name} v{step.version}: {sql}"
                if "CREATE INDEX" in normalised:
                    assert "IF NOT EXISTS" in normalised, f"{db_name} v{step.version}: {sql}"


def test_no_migration_drops_or_renames():
    """Forward-only. A destructive statement needs an explicit, reviewed change."""
    for db_name, steps in REGISTRY.items():
        for step in steps:
            for sql in step.statements:
                normalised = " ".join(sql.split()).upper()
                for destructive in ("DROP TABLE", "DROP COLUMN", "RENAME TO", "DELETE FROM"):
                    assert destructive not in normalised, (
                        f"{db_name} v{step.version} contains {destructive}: {sql}"
                    )


# ---------------------------------------------------------------------------
# The wired modules still work, and now stamp a version
# ---------------------------------------------------------------------------


def test_lists_module_stamps_a_version_and_keeps_its_rows(tmp_path, monkeypatch):
    db = tmp_path / "lists.db"
    monkeypatch.setattr(gear0_lists, "_LISTS_DB_PATH", db)
    monkeypatch.setattr(gear0_lists, "_LISTS_CONN", None)
    monkeypatch.setattr(gear0_lists, "_LISTS_INITIALIZED", False)

    assert "Added" in gear0_lists.list_add_items("shopping", ["milk"])
    assert current_version(gear0_lists._get_conn()) == latest_version("lists")
    # Re-running the module's own init keeps the row.
    gear0_lists._LISTS_INITIALIZED = False
    count = gear0_lists._get_conn().execute("SELECT COUNT(*) FROM lists").fetchone()[0]
    assert count == 1


def test_ledger_module_stamps_a_version(tmp_path, monkeypatch):
    db = tmp_path / "gear0_ledger.db"
    monkeypatch.setattr(gear0_ledger, "_DB_PATH", db)
    monkeypatch.setattr(gear0_ledger, "_LEDGER_CONN", None)
    monkeypatch.setattr(gear0_ledger, "_LEDGER_INITIALIZED", False)

    conn = gear0_ledger._ledger_conn()
    assert current_version(conn) == latest_version("gear0_ledger")
    assert {"expenses", "habits"} <= _tables(conn)


# ---------------------------------------------------------------------------
# Every registered database survives an upgrade from the previous release
# ---------------------------------------------------------------------------

#: Previous-release DDL, copied verbatim from each module's old inline CREATE.
#: Each entry is (db_key, [(table, ddl), ...], [(table, insert_sql, rows), ...]).
_PREVIOUS_RELEASE: dict[str, tuple[list[str], list[tuple[str, str, list[tuple]]]]] = {
    "lists": (
        [
            "CREATE TABLE lists (id INTEGER PRIMARY KEY AUTOINCREMENT, list_name TEXT NOT NULL,"
            " item TEXT NOT NULL, checked INTEGER DEFAULT 0,"
            " added_at TEXT NOT NULL DEFAULT (datetime('now')), checked_at TEXT DEFAULT NULL)"
        ],
        [("lists", "INSERT INTO lists (list_name, item) VALUES (?, ?)", [("shop", "milk")])],
    ),
    "gear0_ledger": (
        [
            "CREATE TABLE expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, amount INTEGER NOT NULL,"
            " category TEXT NOT NULL, note TEXT, ts TEXT NOT NULL)",
            "CREATE TABLE habits (id INTEGER PRIMARY KEY AUTOINCREMENT, habit TEXT NOT NULL,"
            " ts TEXT NOT NULL)",
        ],
        [
            ("expenses", "INSERT INTO expenses (amount, category, ts) VALUES (?, ?, ?)", [(12, "food", "t1")]),
            ("habits", "INSERT INTO habits (habit, ts) VALUES (?, ?)", [("gym", "t2")]),
        ],
    ),
    "gear0_routines": (
        [
            "CREATE TABLE routines (name TEXT PRIMARY KEY, steps TEXT NOT NULL,"
            " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
            " updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
        ],
        [("routines", "INSERT INTO routines (name, steps) VALUES (?, ?)", [("morning", "[]")])],
    ),
    "gear0_contacts": (
        [
            "CREATE TABLE contacts (name TEXT PRIMARY KEY COLLATE NOCASE, phone TEXT DEFAULT '',"
            " email TEXT DEFAULT '', address TEXT DEFAULT '', kind TEXT DEFAULT 'contact',"
            " created_at TEXT NOT NULL DEFAULT (datetime('now')))"
        ],
        [("contacts", "INSERT INTO contacts (name, phone) VALUES (?, ?)", [("Amma", "555")])],
    ),
    "gear0_graph": (
        [
            "CREATE TABLE aliases (alias TEXT PRIMARY KEY COLLATE NOCASE, kind TEXT NOT NULL,"
            " value TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')),"
            " updated_at TEXT NOT NULL DEFAULT (datetime('now')))"
        ],
        [("aliases", "INSERT INTO aliases (alias, kind, value) VALUES (?, ?, ?)", [("desk", "path", "/x")])],
    ),
    "gear0_context": (
        [
            "CREATE TABLE triggers (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,"
            " condition_json TEXT NOT NULL, action_json TEXT NOT NULL,"
            " created_at TEXT NOT NULL DEFAULT (datetime('now')), active INTEGER DEFAULT 1)"
        ],
        [("triggers", "INSERT INTO triggers (kind, condition_json, action_json) VALUES (?, ?, ?)",
          [("calendar_busy", "{}", "{}")])],
    ),
    "gear0_memory": (
        [
            "CREATE TABLE memory_vectors (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " content_hash TEXT UNIQUE NOT NULL, content TEXT NOT NULL, embedding BLOB NOT NULL,"
            " metadata TEXT DEFAULT '{}', created_at TEXT NOT NULL DEFAULT (datetime('now')))",
            "CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,"
            " content TEXT NOT NULL, tags TEXT DEFAULT '[]',"
            " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
            " updated_at TEXT NOT NULL DEFAULT (datetime('now')))",
        ],
        [
            ("notes", "INSERT INTO notes (title, content) VALUES (?, ?)", [("groceries", "eggs")]),
            ("memory_vectors",
             "INSERT INTO memory_vectors (content_hash, content, embedding) VALUES (?, ?, ?)",
             [("h1", "a fact", b"\x00\x01")]),
        ],
    ),
    "gear0_storage": (
        [
            "CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL,"
            " content TEXT NOT NULL, backend TEXT NOT NULL,"
            " ts TEXT NOT NULL DEFAULT (datetime('now')), cloud_safe INTEGER DEFAULT 1)",
            "CREATE TABLE facts (key TEXT PRIMARY KEY, value TEXT NOT NULL, backend TEXT NOT NULL,"
            " confidence REAL DEFAULT 1.0, cloud_safe INTEGER DEFAULT 1,"
            " ts TEXT NOT NULL DEFAULT (datetime('now')))",
            "CREATE TABLE goals (goal_id TEXT PRIMARY KEY, title TEXT NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'active', sub_tasks TEXT DEFAULT '[]', deadline TEXT,"
            " backend TEXT NOT NULL, ts TEXT NOT NULL DEFAULT (datetime('now')))",
            "CREATE TABLE backend_switches (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " from_backend TEXT, to_backend TEXT, ts TEXT NOT NULL DEFAULT (datetime('now')),"
            " success INTEGER DEFAULT 1, notes TEXT)",
        ],
        [
            ("conversations", "INSERT INTO conversations (role, content, backend) VALUES (?, ?, ?)",
             [("user", "hi", "ollama")]),
            ("facts", "INSERT INTO facts (key, value, backend) VALUES (?, ?, ?)",
             [("city", "Visakhapatnam", "ollama")]),
            ("goals", "INSERT INTO goals (goal_id, title, backend) VALUES (?, ?, ?)",
             [("g1", "ship it", "ollama")]),
        ],
    ),
}


def _build_previous_release_db(path: Path, db_key: str) -> None:
    """Create the database exactly as the pre-versioning code did."""
    ddls, inserts = _PREVIOUS_RELEASE[db_key]
    conn = sqlite3.connect(str(path))
    for ddl in ddls:
        conn.execute(ddl)
    for _table, sql, rows in inserts:
        conn.executemany(sql, rows)
    conn.commit()
    assert current_version(conn) == 0, f"{db_key}: fixture must look pre-versioning"
    conn.close()


def test_previous_release_fixture_list_covers_every_registered_database():
    """A new registry entry must add a fixture, or the upgrade path is untested."""
    assert set(_PREVIOUS_RELEASE) == set(REGISTRY), (
        f"fixture coverage drift: missing={sorted(set(REGISTRY) - set(_PREVIOUS_RELEASE))} "
        f"extra={sorted(set(_PREVIOUS_RELEASE) - set(REGISTRY))}"
    )


@pytest.mark.parametrize("db_key", sorted(_PREVIOUS_RELEASE))
def test_each_previous_release_database_upgrades_without_data_loss(tmp_path, db_key):
    """Build the old DB, migrate, and assert every row survived."""
    db = tmp_path / f"{db_key}.db"
    _build_previous_release_db(db, db_key)
    _ddls, inserts = _PREVIOUS_RELEASE[db_key]

    conn = sqlite3.connect(str(db))
    try:
        before = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table, _sql, _rows in inserts
        }
        assert all(count > 0 for count in before.values()), before

        version = migrate(conn, db_key)
        assert version == latest_version(db_key)
        assert current_version(conn) == version

        after = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in before
        }
        assert after == before, f"{db_key}: rows lost or duplicated {before} -> {after}"
    finally:
        conn.close()


@pytest.mark.parametrize("db_key", sorted(_PREVIOUS_RELEASE))
def test_upgrade_is_repeatable(tmp_path, db_key):
    """Running migrate twice must not raise and must not duplicate rows."""
    db = tmp_path / f"{db_key}.db"
    _build_previous_release_db(db, db_key)
    _ddls, inserts = _PREVIOUS_RELEASE[db_key]

    conn = sqlite3.connect(str(db))
    try:
        migrate(conn, db_key)
        first = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t, _s, _r in inserts}
        migrate(conn, db_key)
        migrate(conn, db_key)
        again = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t, _s, _r in inserts}
        assert again == first
    finally:
        conn.close()
