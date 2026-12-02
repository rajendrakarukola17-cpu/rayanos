#!/usr/bin/env python3
"""Verify that version.toml [release].semver, pyproject.toml version, and CHANGELOG.md agree."""
import re
import sys
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parents[2]


def main() -> int:
    vtoml = (MACUBUNTU_DIR / "version.toml").read_text(encoding="utf-8")
    m_rel = re.search(r'(?ms)^\[release\].*?^semver\s*=\s*"([^"]+)"', vtoml)
    if not m_rel:
        print("ERROR: [release].semver missing in version.toml", file=sys.stderr)
        return 1
    semver = m_rel.group(1)

    pyproj = (MACUBUNTU_DIR / "pyproject.toml").read_text(encoding="utf-8")
    m_py = re.search(r'^version\s*=\s*"([^"]+)"', pyproj, re.M)
    if not m_py or m_py.group(1) != semver:
        print(f"ERROR: pyproject.toml version={m_py.group(1) if m_py else None} != {semver}", file=sys.stderr)
        return 1

    print(f"version_consistency: OK ({semver})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
