#!/usr/bin/env python3
"""Verify that tool pins in macubuntu/requirements-dev.txt match CI pip install commands."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def parse_pins(text: str, *, pip_only: bool = False) -> dict[str, str]:
    pins: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if pip_only and "pip install" not in line:
            continue
        for m in re.finditer(r"([A-Za-z0-9_.-]+)==([0-9][A-Za-z0-9.+-]*)", line):
            pins[m.group(1).lower()] = m.group(2)
    return pins


def main() -> int:
    dev = parse_pins((ROOT / "macubuntu/requirements-dev.txt").read_text(encoding="utf-8"))
    req_ci = parse_pins((ROOT / "macubuntu/tools/requirements-ci.txt").read_text(encoding="utf-8"))
    ci = parse_pins((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"), pip_only=True)
    celina_ci = parse_pins((ROOT / ".github/workflows/celina-ci.yml").read_text(encoding="utf-8"), pip_only=True)

    errors: list[str] = []
    for tool in ("pytest", "pytest-asyncio", "ruff", "bandit", "pip-audit"):
        if tool in dev and tool in ci and dev[tool] != ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != ci.yml={ci[tool]}")
        if tool in dev and tool in celina_ci and dev[tool] != celina_ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != celina-ci.yml={celina_ci[tool]}")

    for pkg in ("requests", "pytest", "pytest-asyncio", "pytest-cov", "pyyaml", "httpx", "filelock"):
        if pkg in req_ci and pkg in ci and req_ci[pkg] != ci[pkg]:
            errors.append(f"{pkg}: requirements-ci.txt={req_ci[pkg]} != ci.yml={ci[pkg]}")
        if pkg in req_ci and pkg in dev and req_ci[pkg] != dev[pkg]:
            errors.append(f"{pkg}: requirements-ci.txt={req_ci[pkg]} != requirements-dev.txt={dev[pkg]}")

    if errors:
        for e in errors:
            print(f"PIN_DRIFT: {e}", file=sys.stderr)
        return 1
    print("tool_pins_sync: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
