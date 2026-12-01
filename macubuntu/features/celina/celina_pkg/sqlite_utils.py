"""Production SQLite connection defaults.

Celina runs several concurrent processes (daemon, Proactive Observer, L7
Patcher, Planner, Island UI) against a handful of SQLite files. SQLite's
defaults are tuned for a single process: rollback journalling, no busy
handling, and ``synchronous=FULL``. Under concurrency that surfaces as
``sqlite3.OperationalError: database is locked``, which callers tend to catch
and swallow, so the failure is silent and data is dropped.

This module centralises the connection settings so every caller agrees.

WHY THERE IS ONLY ONE TIMEOUT KNOB
----------------------------------
``sqlite3.connect(timeout=...)`` and ``PRAGMA busy_timeout=N`` set the *same*
underlying value, and the last one written silently wins. Measured:

    connect(timeout=30) + PRAGMA busy_timeout=5000 -> effective 5000 ms
    connect(timeout=5) + PRAGMA busy_timeout=30000 -> effective 30000 ms

So issuing both is not "belt and braces", it is a bug waiting for someone to
edit one of the two numbers. We pass ``timeout=`` to ``connect()`` and never
emit the duplicated PRAGMA.

SCOPE NOTE ON THE TASK THIS CAME FROM
-------------------------------------
Only connections that can actually take a write path are migrated. Read-only
connections (``mode=ro`` URIs) are deliberately left alone: they cannot change
journal mode, and ``PRAGMA journal_mode=WAL`` on a read-only handle raises.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_BUSY_TIMEOUT_SECONDS",
    "configure_production_connection",
    "init_production_db",
    "is_wal_applicable",
]

#: How long SQLite waits for a write lock before raising "database is locked".
#: 5s (the previous max in-tree value) is too short when the L7 patcher and the
#: observer contend; 30s is long enough to ride out a checkpoint.
DEFAULT_BUSY_TIMEOUT_SECONDS = 30.0


def is_wal_applicable(db_path: str | Path | None) -> bool:
    """True if ``db_path`` is a real, persistent, writable file.

    WAL is meaningless for in-memory databases and is not supported for
    temporary files, and asking a read-only handle to switch journal mode
    raises. Callers use this to decide whether to set the pragmas at all.
    """
    if db_path is None:
        return False
    text = str(db_path)
    if not text or text == ":memory:" or text.startswith("file::memory:"):
        return False
    if text.startswith("file:"):
        # URI form; may carry mode=ro / immutable=1, which cannot switch
        # journal mode. Callers using URIs should pass wal=False explicitly.
        return False
    # NOTE: a path *under* /tmp is a normal database file and WAL applies.
    # Only the tempfile case (empty path) is excluded, above.
    return True


def configure_production_connection(
    conn: sqlite3.Connection, *, wal: bool = True
) -> sqlite3.Connection:
    """Apply production pragmas to an already-open connection.

    Use this when the connection is created elsewhere (or by aiosqlite) and
    cannot be routed through :func:`init_production_db`.

    ``wal=False`` still applies ``synchronous=NORMAL``, which is safe and
    beneficial without WAL.
    """
    if wal:
        # Returns the resulting mode; ignore it — a database may already have
        # been switched by a peer process, and WAL is per-file (persistent).
        conn.execute("PRAGMA journal_mode=WAL;")
        # NORMAL is the correct durability/throughput trade-off *with* WAL:
        # transactions survive process crashes, only an OS crash can lose the
        # last commit. With rollback journalling this would be unsafe.
        conn.execute("PRAGMA synchronous=NORMAL;")
    else:
        conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_production_db(
    db_path: str | Path,
    *,
    timeout: float = DEFAULT_BUSY_TIMEOUT_SECONDS,
    check_same_thread: bool = True,
    detect_types: int = 0,
    row_factory: Any | None = None,
    **connect_kwargs: Any,
) -> sqlite3.Connection:
    """Open ``db_path`` with production settings (WAL + NORMAL + busy timeout).

    Parameters
    ----------
    db_path:
        Database path. ``:memory:`` and temp paths are opened normally but
        skip the WAL pragma, which cannot apply to them.
    timeout:
        Busy-lock timeout in **seconds** (SQLite's native unit). This is the
        single knob — see the module docstring for why no duplicate
        ``PRAGMA busy_timeout`` is issued.
    check_same_thread:
        Passed through to ``sqlite3.connect``. Set False only for connections
        shared across threads under an external lock.
    row_factory, detect_types, **connect_kwargs:
        Passed through unchanged.

    Returns
    -------
    An open ``sqlite3.Connection``; the caller owns closing it.
    """
    conn = sqlite3.connect(
        str(db_path),
        timeout=timeout,
        check_same_thread=check_same_thread,
        detect_types=detect_types,
        **connect_kwargs,
    )
    if row_factory is not None:
        conn.row_factory = row_factory
    return configure_production_connection(conn, wal=is_wal_applicable(db_path))


def init_production_db_async_apply(conn: Any) -> None:  # pragma: no cover - thin alias
    """Deprecated shim kept for callers that only have an open handle."""
    configure_production_connection(conn, wal=True)
