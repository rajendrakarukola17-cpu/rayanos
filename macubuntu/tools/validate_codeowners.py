#!/usr/bin/env python3
"""Verify that GitHub can actually read and enforce this repo's CODEOWNERS.

A CODEOWNERS file is one of the easier controls to get wrong in a way that is
completely silent: GitHub only reads three specific paths, only matches
root-relative patterns, and only resolves owners who are users with write access
(or teams, which must exist in an organisation). Get any of those wrong and the
file still parses, still looks authoritative, and enforces nothing.

That is not hypothetical here. `macubuntu/CODEOWNERS` declared owners for the
approval layer, the evidence ledger, the egress policy and the CI workflows.
GitHub never read it -- wrong location -- and could not have matched its
patterns or its team handles even if it had.

This script fails when:

  * none of the three readable locations exists;
  * a pattern names a path that does not exist at that location;
  * the CI workflows are not owned (they define the gates judging everything
    else);
  * an owner is a team handle, which cannot resolve on a user-owned repository.

Usage:
    python3 tools/validate_codeowners.py [--repo-root PATH]
"""

from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

# GitHub checks these in order and uses the first that exists.
CODEOWNERS_LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")

# The gates that judge every other change. A repository where these can be
# edited without review has no meaningful review requirement anywhere.
REQUIRED_PATTERNS = ("/.github/workflows/",)

TEAM_HANDLE_HINT = (
    "team handles (@org/team) only resolve inside an organisation; "
    "on a user-owned repository they match nobody"
)


def _iter_rules(text: str) -> list[tuple[str, list[str], int]]:
    """Yield (pattern, owners, line_number) for each rule line."""
    rules = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        rules.append((parts[0], parts[1:], lineno))
    return rules


def _pattern_exists(repo_root: Path, pattern: str) -> bool:
    """Whether a CODEOWNERS pattern refers to something that exists.

    Patterns are matched from the repository root. A leading slash is optional in
    GitHub's grammar; a trailing slash means "directory".
    """
    if pattern == "*":
        return True

    rel = pattern.lstrip("/").rstrip("/")
    if any(ch in rel for ch in "*?["):
        return bool(glob.glob(str(repo_root / rel)))
    return (repo_root / rel).exists()


def validate(repo_root: Path) -> list[str]:
    """Return a list of problems; empty means the file is enforceable."""
    problems: list[str] = []

    found = next(
        (repo_root / loc for loc in CODEOWNERS_LOCATIONS if (repo_root / loc).is_file()),
        None,
    )
    if found is None:
        return [
            "no CODEOWNERS at any location GitHub reads "
            f"({', '.join(CODEOWNERS_LOCATIONS)}) -- no review requirement can be enforced"
        ]

    text = found.read_text(encoding="utf-8")
    rules = _iter_rules(text)
    if not rules:
        return [f"{found.relative_to(repo_root)} contains no rules"]

    patterns = {pattern for pattern, _owners, _ln in rules}

    for required in REQUIRED_PATTERNS:
        if required not in patterns:
            problems.append(
                f"CI workflows are unowned: no `{required}` rule, so a change to the "
                "gates requires no owner review"
            )

    for pattern, owners, lineno in rules:
        if not _pattern_exists(repo_root, pattern):
            problems.append(
                f"line {lineno}: pattern `{pattern}` matches nothing at the repository "
                "root (patterns are root-relative, not relative to any subdirectory)"
            )
        if not owners:
            problems.append(f"line {lineno}: pattern `{pattern}` declares no owner")
        for owner in owners:
            # `@org/team` is the only handle shape that is definitionally a team.
            if owner.startswith("@") and "/" in owner:
                problems.append(
                    f"line {lineno}: owner `{owner}` is a team handle -- {TEAM_HANDLE_HINT}"
                )
            elif not re.fullmatch(r"@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", owner):
                problems.append(f"line {lineno}: `{owner}` is not a valid CODEOWNERS owner")

    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="repository root (default: two levels above this script)",
    )
    args = parser.parse_args(argv)

    problems = validate(args.repo_root)
    if problems:
        print(f"CODEOWNERS is not enforceable in {args.repo_root}:")
        for problem in problems:
            print(f"  FAIL {problem}")
        return 1

    print(f"CODEOWNERS OK: {args.repo_root}/.github/CODEOWNERS is readable and covers the CI gates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
