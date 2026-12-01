"""Explicit SQLite cutover planning and copying; this does not switch runtime paths.

Only directories explicitly supplied on the command line are examined. The
operator must stop ALL old writers before applying; the flag is an assertion,
not a service-state check. A batch is not transactional and races or a crash can
leave published databases that require manual review. Never use this as proof of
secure or complete migration without an independent cutover review.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any

from . import db_migration


def _checked_path(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"paths must be absolute without '..': {path}")
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f"symlink path is not permitted: {part}")
    return path


def plan(
    source_dirs: list[Path],
    destination_dir: Path,
    name_mappings: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Read-only inventory of direct ``*.db`` children, with conflict checks."""
    if not source_dirs:
        raise ValueError("at least one source directory is required")
    destination_dir = _checked_path(destination_dir)
    if os.path.lexists(destination_dir) and not destination_dir.is_dir():
        raise ValueError(f"destination directory is not a directory: {destination_dir}")
    sources = [_checked_path(path) for path in source_dirs]
    if len(set(sources)) != len(sources):
        raise ValueError("source directories must be distinct")
    for source in sources:
        if not source.is_dir():
            raise ValueError(f"source directory does not exist or is not a directory: {source}")
        if destination_dir.is_relative_to(source) or source.is_relative_to(destination_dir):
            raise ValueError("source and destination directories must not overlap")

    mappings: dict[Path, str] = {}
    for raw_source, name in name_mappings or []:
        mapped_source = _checked_path(Path(raw_source))
        if (
            not name.endswith(".db")
            or name == ".db"
            or Path(name).name != name
            or "\\x00" in name
            or "/" in name
        ):
            raise ValueError(f"invalid mapped database name: {name!r}")
        if mapped_source in mappings:
            raise ValueError(f"duplicate source name mapping: {mapped_source}")
        if mapped_source.parent not in sources:
            raise ValueError(
                f"mapped source is not in an explicit source directory: {mapped_source}"
            )
        mappings[mapped_source] = name

    conflicts: list[dict[str, str]] = []
    by_name: dict[str, list[Path]] = {}
    seen_sources: set[Path] = set()
    for directory in sources:
        for item in sorted(directory.iterdir()):
            name = item.name
            if name.endswith((".db-wal", ".db-shm", ".db-journal")):
                if item.is_symlink():
                    conflicts.append({"kind": "symlink-sidecar", "path": str(item)})
                    continue
                if not item.is_file():
                    conflicts.append({"kind": "nonfile-sidecar", "path": str(item)})
                    continue
                suffix = name.rsplit("-", 1)[1]
                base = item.with_name(name[: -(len(suffix) + 1)])
                if suffix == "journal":
                    conflicts.append({"kind": "rollback-journal", "path": str(item)})
                elif not os.path.lexists(base):
                    conflicts.append({"kind": "orphan-sidecar", "path": str(item)})
                continue
            if not name.endswith(".db"):
                continue
            if item.is_symlink() or not item.is_file():
                conflicts.append({"kind": "symlink-or-nonfile-source", "path": str(item)})
                continue
            seen_sources.add(item)
            by_name.setdefault(mappings.get(item, name), []).append(item)

    if missing := mappings.keys() - seen_sources:
        raise ValueError(f"mapped source not found in inventory: {sorted(map(str, missing))}")

    entries: list[dict[str, str]] = []
    for name, candidates in sorted(by_name.items()):
        target = destination_dir / name
        if len(candidates) != 1:
            for item in candidates:
                conflicts.append({"kind": "duplicate-source-name", "path": str(item)})
                entries.append(
                    {"source": str(item), "destination": str(target), "status": "conflict"}
                )
            continue
        source = candidates[0]
        receipt = target.with_name(target.name + ".cutover.json")
        if db_migration._receipt_matches(source, target):
            status = "already-completed"
        elif not os.path.lexists(target) and db_migration._has_destination_sidecars(target):
            status = "conflict"
            conflicts.append({"kind": "destination-sidecar", "path": str(target)})
        elif os.path.lexists(target) or os.path.lexists(receipt):
            status = "conflict"
            conflicts.append({"kind": "destination-exists", "path": str(target)})
        else:
            status = "ready"
        entries.append({"source": str(source), "destination": str(target), "status": status})
    return {"mode": "plan", "entries": entries, "conflicts": conflicts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        action="append",
        type=Path,
        required=True,
        help="explicit legacy directory; repeat for every relevant source",
    )
    parser.add_argument(
        "--destination-dir",
        type=Path,
        required=True,
        help="explicit destination database directory",
    )
    parser.add_argument(
        "--map-name",
        nargs=2,
        action="append",
        default=[],
        metavar=("SOURCE_DB", "TARGET_NAME"),
        help="map an inventoried absolute source to a distinct .db filename; repeat as needed",
    )
    parser.add_argument("--apply", action="store_true", help="copy after conflict checks")
    parser.add_argument(
        "--writers-stopped",
        action="store_true",
        help="assert all legacy writers are stopped (not automatically verified)",
    )
    args = parser.parse_args(argv)
    if args.apply and not args.writers_stopped:
        parser.error("--apply requires --writers-stopped (stop all legacy writers first)")
    if args.writers_stopped and not args.apply:
        parser.error("--writers-stopped requires --apply")
    try:
        result = plan(args.source_dir, args.destination_dir, args.map_name)
    except (OSError, ValueError) as exc:
        print(f"Cutover plan refused: {exc}", file=sys.stderr)
        return 2
    if args.apply:
        result["mode"] = "apply"
        if not result["entries"]:
            result["conflicts"].append({"kind": "no-databases", "path": ""})
    if not result["conflicts"] and args.apply:
        for entry in result["entries"]:
            if entry["status"] != "ready":
                continue
            try:
                status = db_migration.complete_cutover(
                    Path(entry["source"]),
                    Path(entry["destination"]),
                    writers_stopped=True,
                )
            except (OSError, ValueError, sqlite3.Error, TimeoutError) as exc:
                entry["status"] = "error"
                result["conflicts"].append(
                    {"kind": "copy-error", "path": entry["source"], "detail": str(exc)}
                )
                break
            entry["status"] = status
            if status not in {"copied", "already-completed"}:
                result["conflicts"].append({"kind": status, "path": entry["source"]})
                break
    if args.apply and result["conflicts"]:
        for entry in result["entries"]:
            if entry["status"] == "ready":
                entry["status"] = "not-attempted"
    print(json.dumps(result, sort_keys=True))
    return 1 if result["conflicts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
