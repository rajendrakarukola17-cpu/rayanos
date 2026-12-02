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
    ci = parse_pins((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"), pip_only=True)
    celina_ci = parse_pins((ROOT / ".github/workflows/celina-ci.yml").read_text(encoding="utf-8"), pip_only=True)

    errors: list[str] = []
    for tool in ("pytest", "pytest-asyncio", "ruff", "bandit", "pip-audit"):
        if tool in dev and tool in ci and dev[tool] != ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != ci.yml={ci[tool]}")
        if tool in dev and tool in celina_ci and dev[tool] != celina_ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != celina-ci.yml={celina_ci[tool]}")

    # Packages that macubuntu/features/celina/requirements.txt and
    # macubuntu/requirements-dev.txt BOTH pin, and that baseline.yml installs in
    # a single `pip install -r ... -r ...` call. Two different pins of the same
    # package is an unsatisfiable request, so that job fails in "Install
    # dependencies" before it runs a single test:
    #
    #   ERROR: Cannot install jsonschema==4.25.1 and jsonschema==4.26.0 because
    #          these package versions have conflicting dependencies.
    #
    # This has now happened twice (4.23.0/4.25.1, then 4.25.1/4.26.0), both
    # times because Dependabot updates /macubuntu/features/celina and bumps only
    # that file. The list above deliberately covers lint/test *tooling* only, so
    # it never looked at a runtime dependency like jsonschema.
    runtime = parse_pins(
        (ROOT / "macubuntu/features/celina/requirements.txt").read_text(encoding="utf-8")
    )
    for pkg in sorted(set(dev) & set(runtime)):
        if dev[pkg] != runtime[pkg]:
            errors.append(
                f"{pkg}: requirements-dev.txt={dev[pkg]} "
                f"!= features/celina/requirements.txt={runtime[pkg]} "
                f"(both are installed together by baseline.yml)"
            )

    if errors:
        for e in errors:
            print(f"PIN_DRIFT: {e}", file=sys.stderr)
        return 1
    print("tool_pins_sync: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
