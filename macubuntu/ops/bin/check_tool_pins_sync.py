#!/usr/bin/env python3
"""Verify that pinned Python deps agree across the files CI installs them from.

Covers the dev and CI requirements, the runtime requirements and installer
lock, and the two workflow pip install lines.
"""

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
    celina_ci = parse_pins(
        (ROOT / ".github/workflows/celina-ci.yml").read_text(encoding="utf-8"), pip_only=True
    )
    # requirements-ci.txt is what ops-layer.yml installs. This script never read
    # it, so nothing it pins was checked against anything.
    req_ci = parse_pins((ROOT / "macubuntu/tools/requirements-ci.txt").read_text(encoding="utf-8"))

    errors: list[str] = []
    for tool in ("pytest", "pytest-asyncio", "ruff", "bandit", "pip-audit"):
        if tool in dev and tool in ci and dev[tool] != ci[tool]:
            errors.append(f"{tool}: requirements-dev.txt={dev[tool]} != ci.yml={ci[tool]}")
        if tool in dev and tool in celina_ci and dev[tool] != celina_ci[tool]:
            errors.append(
                f"{tool}: requirements-dev.txt={dev[tool]} != celina-ci.yml={celina_ci[tool]}"
            )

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
    lock = parse_pins(
        (ROOT / "macubuntu/features/celina/requirements.lock").read_text(encoding="utf-8")
    )
    for pkg, pin in sorted(runtime.items()):
        if lock.get(pkg) != pin:
            errors.append(
                f"{pkg}: features/celina/requirements.txt={pin} "
                f"!= requirements.lock={lock.get(pkg, 'missing')}"
            )
    for pkg in sorted(set(dev) & set(runtime)):
        if dev[pkg] != runtime[pkg]:
            errors.append(
                f"{pkg}: requirements-dev.txt={dev[pkg]} "
                f"!= features/celina/requirements.txt={runtime[pkg]} "
                f"(both are installed together by baseline.yml)"
            )

    # tools/requirements-ci.txt is installed by ops-layer.yml, and its own
    # header asks that it not drift from ci.yml. Nothing enforced that: this
    # script never read the file. Dependabot bumps macubuntu/tools on its own
    # schedule while ci.yml and requirements-dev.txt are advanced by hand, so
    # six pins had rotted apart silently (pytest, pytest-cov, pytest-asyncio,
    # PyYAML, httpx, filelock).
    #
    # Scope is `set(req_ci) & set(other)`, not a hardcoded tool list: whatever
    # these files pin in common must agree. requirements-ci.txt is deliberately
    # NOT compared against features/celina/requirements.txt -- that is a
    # different tier (ops tooling vs the Celina runtime), the two are never
    # installed together, and a difference there is legitimate.
    for other, other_path in (
        (dev, "requirements-dev.txt"),
        (ci, "ci.yml"),
        (celina_ci, "celina-ci.yml"),
    ):
        for pkg in sorted(set(req_ci) & set(other)):
            if req_ci[pkg] != other[pkg]:
                errors.append(
                    f"{pkg}: tools/requirements-ci.txt={req_ci[pkg]} != {other_path}={other[pkg]}"
                )

    if errors:
        for e in errors:
            print(f"PIN_DRIFT: {e}", file=sys.stderr)
        return 1
    print("tool_pins_sync: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
