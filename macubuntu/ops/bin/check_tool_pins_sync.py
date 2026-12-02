#!/usr/bin/env python3
"""Verify that tool pins in macubuntu/requirements-dev.txt match CI workflows."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def parse_pins(text: str) -> dict[str, str]:
    return {m.group(1).lower(): m.group(2) for m in re.finditer(r"([A-Za-z0-9_.-]+)==([0-9][A-Za-z0-9.+-]*)", text)}


def main() -> int:
    dev = parse_pins((ROOT / "macubuntu/requirements-dev.txt").read_text(encoding="utf-8"))
    ci = parse_pins((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    celina_ci = parse_pins((ROOT / ".github/workflows/celina-ci.yml").read_text(encoding="utf-8"))

    errors: list[str] = []
    for tool in ("pytest", "ruff", "bandit", "pip-audit"):
        if tool in dev and tool in ci and dev[tool] != ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != ci.yml={ci[tool]}")
        if tool in dev and tool in celina_ci and dev[tool] != celina_ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != celina-ci.yml={celina_ci[tool]}")

    if errors:
        for e in errors:
            print(f"PIN_DRIFT: {e}", file=sys.stderr)
        return 1
    print("tool_pins_sync: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
