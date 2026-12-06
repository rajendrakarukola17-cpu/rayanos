#!/usr/bin/env python3
"""Validate a filled model-pins file before it becomes a pinning PR.

Input: the JSON produced by tools/pin_models.py (pins.proposed.json) —
a list of rows with filename / revision / sha256 / size / license —
reviewed by the owner per models/RY03_PINNING_RUNBOOK.md.

This checker refuses anything that looks guessed, empty or malformed:

* every MANIFEST entry must be present, with no extras;
* ``revision`` must be exactly 40 lowercase hex chars;
* ``sha256`` must be exactly 64 lowercase hex chars and not a trivial
  fake (all-same-digit, all-zero, sequential);
* ``license`` must be a real, non-empty value — NOT PUBLISHED IN
  MODEL CARD, unknown/TODO/TBD/none and friends are refused;
* ``size`` must be a positive integer (>= 1024 bytes: smaller is an
  LFS pointer, not a model).

Exit 0 = the file is fit to open the pinning PR with. Exit 1 = at
least one row is refused, each named. It invents nothing and edits
nothing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "features" / "celina"))
from celina_pkg.download_models import MANIFEST  # noqa: E402

_REV_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_BAD_LICENCES = {
    "",
    "unknown",
    "not published in model card",
    "not published",
    "none",
    "n/a",
    "todo",
    "tbd",
    "-",
}
_MIN_SIZE = 1024


def _looks_invented(sha: str) -> bool:
    return len(set(sha)) <= 2 or sha in {"".join(str(i % 10) for i in range(64))}


def check_rows(rows: object, expected_names: list[str]) -> list[str]:
    """Return a list of refusal reasons (empty = fit for a PR)."""
    problems: list[str] = []
    if not isinstance(rows, list):
        return ["pins file must be a JSON list of rows"]
    by_name: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("filename"):
            problems.append(f"row without a filename: {row!r}")
            continue
        name = str(row["filename"])
        if name in by_name:
            problems.append(f"{name}: duplicate row")
        by_name[name] = row
    for name in expected_names:
        if name not in by_name:
            problems.append(f"{name}: missing from pins file")
    for name in by_name:
        if name not in expected_names:
            problems.append(f"{name}: not in MANIFEST (extra row)")
    for name, row in by_name.items():
        rev = str(row.get("revision") or "")
        if not _REV_RE.match(rev):
            problems.append(f"{name}: revision is not 40 lowercase hex ({rev!r})")
        sha = str(row.get("sha256") or "")
        if not _SHA_RE.match(sha):
            problems.append(f"{name}: sha256 is not 64 lowercase hex ({sha[:20]!r}...)")
        elif _looks_invented(sha):
            problems.append(
                f"{name}: sha256 looks invented ({sha[:16]}...) — refusing guessed pins"
            )
        licence = str(row.get("license") or "").strip()
        if licence.lower() in _BAD_LICENCES:
            problems.append(f"{name}: licence is not verified ({licence!r})")
        size = row.get("size")
        if not isinstance(size, int) or isinstance(size, bool) or size < _MIN_SIZE:
            problems.append(f"{name}: size is not a plausible model size ({size!r})")
        if str(row.get("status") or "RESOLVED") != "RESOLVED":
            problems.append(f"{name}: status is {row.get('status')!r}, not RESOLVED")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pins_file", type=Path, help="filled pins.proposed.json to validate")
    args = ap.parse_args(argv)
    try:
        rows = json.loads(args.pins_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"REFUSED: cannot read pins file: {exc}", file=sys.stderr)
        return 1
    expected = [str(name) for name in MANIFEST]
    problems = check_rows(rows, expected)
    if problems:
        print(f"REFUSED: {len(problems)} problem(s); this file must not become a pinning PR:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"OK: {len(rows)} pins are well-formed, licensed and complete against MANIFEST.")
    print("Next: apply to MANIFEST in a dedicated pinning PR per models/RY03_PINNING_RUNBOOK.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
