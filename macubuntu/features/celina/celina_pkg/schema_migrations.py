"""Forward-only SQLite schema migrations, keyed on ``PRAGMA user_version``.

Why this exists
---------------
Every Celina SQLite database is created with ``CREATE TABLE IF NOT EXISTS`` and
nothing else. That works until a release needs to change a column: ``IF NOT
EXISTS`` silently does nothing to an existing database, so the old shape stays
and the new code reads columns that are not there. There is also no way to tell
which shape a database is in, because no database records a version.

``PRAGMA user_version`` is a 32-bit integer SQLite keeps in the file header. It
costs nothing to read, is written atomically with the surrounding transaction,
and needs no extra table.

The baseline-version problem
----------------------------
Databases written by every release before this module have ``user_version = 0``
*and* the full schema already. So migration 1 must be written with
``IF NOT EXISTS``: on a fresh database it builds the schema, on an existing one
it is a no-op that only stamps the version. That is what makes an in-place
upgrade of a real user database safe, and
``tests/test_schema_migrations.py::test_previous_release_fixture_upgrades_without_data_loss``
proves it against a fixture built by the old creation path.

Downgrade is refused, not attempted
-----------------------------------
If a database reports a version newer than this build knows, a newer Celina
wrote it. This module raises instead of guessing: continuing would either drop
a column the new code needs or write rows in a shape the new code cannot read.
The recovery path is a checkpoint restore (``gear0_storage.restore_checkpoint``),
which is tested separately.

Usage
-----
    from celina_pkg.schema_migrations import migrate

    migrate(conn, "lists")  # idempotent; called after opening the connection
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Final


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer Celina than this one knows about."""

    def __init__(self, db_name: str, found: int, latest: int) -> None:
        super().__init__(
            f"'{db_name}' is at schema version {found}, but this build only knows up to "
            f"{latest}. Refusing to open it: a newer Celina wrote this database. "
            f"Restore a checkpoint from before that upgrade, or upgrade Celina."
        )
        self.db_name = db_name
        self.found = found
        self.latest = latest


@dataclass(frozen=True)
class Migration:
    """One forward step. ``statements`` run in order inside one transaction."""

    version: int
    description: str
    statements: tuple[str, ...]


#: Database name -> migrations in ascending version order, starting at 1.
#: A database is added here only when its first migration is written; the
#: registry is the list of databases that have been cut over.
REGISTRY: Final[dict[str, tuple[Migration, ...]]] = {
    "lists": (
        Migration(
            version=1,
            description="shopping/task lists (baseline, matches pre-versioning schema)",
            statements=(
                """
                CREATE TABLE IF NOT EXISTS lists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    list_name TEXT NOT NULL,
                    item TEXT NOT NULL,
                    checked INTEGER DEFAULT 0,
                    added_at TEXT NOT NULL DEFAULT (datetime('now')),
                    checked_at TEXT DEFAULT NULL
                )
                """,
                "CREATE INDEX IF NOT EXISTS idx_lists_name ON lists(list_name)",
            ),
        ),
    ),
    "gear0_ledger": (
        Migration(
            version=1,
            description="expenses + habits (baseline, matches pre-versioning schema)",
            statements=(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    note TEXT,
                    ts TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    habit TEXT NOT NULL,
                    ts TEXT NOT NULL
                )
                """,
            ),
        ),
    ),
}


def latest_version(db_name: str) -> int:
    """Highest migration version known for ``db_name`` (0 if unregistered)."""
    steps = REGISTRY.get(db_name, ())
    return steps[-1].version if steps else 0


def current_version(conn: sqlite3.Connection) -> int:
    """``PRAGMA user_version`` -- the version stored in the database file."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def migrate(conn: sqlite3.Connection, db_name: str) -> int:
    """Bring ``conn`` up to the latest known version for ``db_name``.

    Returns the version the database is at afterwards. Safe to call on every
    open: when already current it does no work and no write.

    Raises ``SchemaTooNewError`` if the database is newer than this build, and
    ``KeyError`` if ``db_name`` has no registered migrations (a typo, not a
    schema condition -- failing loudly beats silently skipping migrations).
    """
    if db_name not in REGISTRY:
        raise KeyError(
            f"no migrations registered for '{db_name}'; "
            f"known: {sorted(REGISTRY)}. Add it to REGISTRY in schema_migrations.py."
        )

    steps = REGISTRY[db_name]
    latest = steps[-1].version if steps else 0
    have = current_version(conn)

    if have > latest:
        raise SchemaTooNewError(db_name, have, latest)
    if have == latest:
        return have

    for step in steps:
        if step.version <= have:
            continue
        # Each step is its own transaction: a failure leaves the database at the
        # last fully-applied version rather than half-way through a step.
        try:
            conn.execute("BEGIN IMMEDIATE")
            for sql in step.statements:
                conn.execute(sql)
            # PRAGMA cannot be parameterised. `step.version` is an int from a
            # frozen registry, never user input.
            conn.execute(f"PRAGMA user_version = {int(step.version)}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        have = step.version

    return have
