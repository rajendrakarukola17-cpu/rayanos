"""Explicit, non-destructive SQLite snapshot copying for storage migration.

A snapshot is not a live synchronization mechanism. Stop legacy writers before
switching applications to a copied database; this helper does not perform that
switch or migrate files merely by being imported.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import time
from pathlib import Path
from .sqlite_utils import init_production_db


def _has_destination_sidecars(destination: Path) -> bool:
    return any(
        os.path.lexists(destination.with_name(destination.name + suffix))
        for suffix in ("-wal", "-shm", "-journal")
    )


def _validate_source_sidecars(source: Path) -> None:
    journal = source.with_name(source.name + "-journal")
    if os.path.lexists(journal):
        raise ValueError("Refusing source rollback journal; manual review required")
    for suffix in ("-wal", "-shm"):
        sidecar = source.with_name(source.name + suffix)
        if sidecar.is_symlink():
            raise ValueError("Refusing symlink SQLite source sidecar")
        if os.path.lexists(sidecar) and not sidecar.is_file():
            raise ValueError("SQLite source sidecar is not a regular file")


def copy_sqlite_database(source: Path, destination: Path) -> str:
    """Copy a SQLite snapshot without replacing an existing destination.

    Return ``copied``, ``source-missing`` or ``destination-exists``. The last
    result is a conflict even on repeat calls: the caller must decide whether
    an existing destination is the one it intended to use. The source remains.
    """
    source, destination = Path(source), Path(destination)
    if (
        os.path.lexists(destination)
        or os.path.lexists(_receipt_path(destination))
        or _has_destination_sidecars(destination)
    ):
        return "destination-exists"
    if source.is_symlink():
        raise ValueError("Refusing symlink SQLite source")
    if not source.exists():
        return "source-missing"
    if not source.is_file():
        raise ValueError("SQLite source is not a regular file")
    _validate_source_sidecars(source)

    destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(name)
    try:
        deadline = time.monotonic() + 10.0

        def progress(_status: int, _remaining: int, _total: int) -> None:
            if time.monotonic() > deadline:
                raise TimeoutError("SQLite snapshot timed out")

        source_uri = source.absolute().as_uri() + "?mode=ro"
        src = sqlite3.connect(source_uri, uri=True, timeout=5.0)
        try:
            dst = init_production_db(temporary, timeout=5.0)
            try:
                src.backup(dst, pages=128, progress=progress, sleep=0.05)
                dst.commit()
            finally:
                dst.close()
        finally:
            src.close()
        # Detect ordinary conflicts that appeared during the snapshot. This
        # check and publication are not atomic against competing processes.
        if os.path.lexists(_receipt_path(destination)) or _has_destination_sidecars(destination):
            return "destination-exists"
        try:
            os.link(temporary, destination)
        except FileExistsError:
            return "destination-exists"
        return "copied"
    finally:
        temporary.unlink(missing_ok=True)


def _receipt_path(destination: Path) -> Path:
    return destination.with_name(destination.name + ".cutover.json")


def _source_state(source: Path) -> list[list[int | str] | None]:
    """Detect ordinary database/WAL changes; not an adversarial race defense."""
    _validate_source_sidecars(source)
    state: list[list[int | str] | None] = []
    for path in (source, source.with_name(source.name + "-wal")):
        if path.is_symlink():
            raise ValueError("Refusing symlink SQLite source or WAL")
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("SQLite source or WAL is not a regular file")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            state.append(None)
        else:
            state.append(
                [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, digest]
            )
    return state


def _receipt_matches(source: Path, destination: Path) -> bool:
    receipt = _receipt_path(destination)
    if (
        receipt.is_symlink()
        or destination.is_symlink()
        or not receipt.is_file()
        or not destination.is_file()
    ):
        return False
    try:
        stat = destination.stat()
        expected = {
            "version": 1,
            "source": str(source.absolute()),
            "destination": str(destination.absolute()),
            "device": stat.st_dev,
            "inode": stat.st_ino,
            "source_state": _source_state(source),
        }
        return destination.is_file() and json.loads(receipt.read_text(encoding="utf-8")) == expected
    except (OSError, UnicodeError, ValueError):
        return False


def resolve_database_path(source: Path, destination: Path) -> Path:
    """Refuse a legacy-to-new path switch unless a matching cutover was recorded."""
    source, destination = Path(source), Path(destination)
    if source.is_symlink() or destination.is_symlink():
        raise PermissionError("Database cutover cannot use symlinks")
    if not os.path.lexists(source) and _has_destination_sidecars(source):
        raise PermissionError("Database cutover has orphan legacy sidecar")
    if os.path.lexists(destination) and not destination.is_file():
        raise PermissionError("Database destination is not a regular file")
    if not os.path.lexists(destination):
        if _has_destination_sidecars(destination):
            raise PermissionError("Database cutover has orphan destination sidecar")
        if os.path.lexists(_receipt_path(destination)):
            raise PermissionError("Database cutover has orphan receipt")
    if os.path.lexists(source) and not _receipt_matches(source, destination):
        raise PermissionError(
            "Database cutover required; stop legacy writers and migrate explicitly"
        )
    return destination


def complete_cutover(source: Path, destination: Path, *, writers_stopped: bool) -> str:
    """Explicitly copy and record a stopped-writer cutover; never overwrite.

    ``writers_stopped`` is an operator assertion, not an OS-enforced guarantee.
    A crash after publishing the database but before the receipt leaves a
    conflict requiring manual review; it does not authorize a cutover.
    """
    if writers_stopped is not True:
        raise PermissionError("Confirm that legacy writers are stopped before cutover")
    source, destination = Path(source), Path(destination)
    if _receipt_matches(source, destination):
        return "already-completed"
    receipt = _receipt_path(destination)
    if os.path.lexists(receipt):
        return "destination-exists"
    before = _source_state(source)
    result = copy_sqlite_database(source, destination)
    if result != "copied":
        return result
    if _source_state(source) != before:
        return "source-changed"

    stat = destination.stat()
    record = {
        "version": 1,
        "source": str(source.absolute()),
        "destination": str(destination.absolute()),
        "device": stat.st_dev,
        "inode": stat.st_ino,
        "source_state": before,
    }
    fd, name = tempfile.mkstemp(prefix=f".{receipt.name}.", suffix=".tmp", dir=receipt.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, receipt)
        except FileExistsError:
            return "destination-exists"
        return "copied"
    finally:
        temporary.unlink(missing_ok=True)
