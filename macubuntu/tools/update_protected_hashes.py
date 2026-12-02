#!/usr/bin/env python3
"""Verify or regenerate SHA-256 digests in selfimprove/protected_hashes.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

MANIFEST_REL = Path("selfimprove/protected_hashes.json")


def _assert_safe_file(root: Path, rel_str: str) -> Path:
    rel = Path(rel_str)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Invalid manifest path: {rel_str}")
    target = root / rel
    for parent in (target, *target.parents):
        if parent == root.parent:
            break
        if parent.is_symlink():
            raise ValueError(f"Symlink in protected path: {rel_str}")
    if not target.is_file():
        raise FileNotFoundError(f"Missing protected file: {target}")
    return target


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".protected_hashes.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Path to the macubuntu project root (default: current directory).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check digests without modifying the manifest (exit 1 on mismatch).",
    )
    args = parser.parse_args()

    root = args.root.resolve()
    manifest_path = root / MANIFEST_REL
    if not manifest_path.is_file():
        print(f"Error: manifest not found at {manifest_path}", file=sys.stderr)
        return 2

    current: dict[str, str] = json.loads(manifest_path.read_text(encoding="utf-8"))
    updated: dict[str, str] = {}
    changed: list[tuple[str, str, str]] = []

    for rel_str in sorted(current):
        target = _assert_safe_file(root, rel_str)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        updated[rel_str] = digest
        if current[rel_str] != digest:
            changed.append((rel_str, current[rel_str], digest))

    if not changed:
        print(f"OK: all {len(updated)} protected hashes match.")
        return 0

    for rel_str, old, new in changed:
        print(f"CHANGED: {rel_str}\n  - {old}\n  + {new}")

    if args.check:
        print(f"{len(changed)} hash mismatch(es) found.", file=sys.stderr)
        return 1

    payload = json.dumps(updated, indent=2, sort_keys=True) + "\n"
    _atomic_write(manifest_path, payload)
    print(f"Updated {len(changed)} hash(es) in {manifest_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
