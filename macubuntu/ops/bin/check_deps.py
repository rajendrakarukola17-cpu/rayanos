#!/usr/bin/env python3
"""Dependency validator for the macubuntu ops layer (Batch 1, A.3).

Compares what is installed against macubuntu/ops/deps.manifest.json.
Read-only: it never installs, upgrades, or edits anything.

Usage:
    check_deps.py                    # full report; exit 1 if a *required* dep is wrong
    check_deps.py --required-only    # only required=True entries (used by install gate)
    check_deps.py --feature airplay  # only binaries belonging to one feature
    check_deps.py --json             # machine-readable

Exit codes: 0 ok (or only advisories) · 1 required failure · 2 bad invocation/manifest

Version parsing is hand-rolled (no `packaging` import): the CI runner and the
target hosts must both be able to run this with stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST = REPO_ROOT / "macubuntu" / "ops" / "deps.manifest.json"

VER_RE = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def parse_version(text: str) -> tuple[int, ...] | None:
    """First version-looking run of digits in a string -> comparable tuple."""
    if not text:
        return None
    m = VER_RE.search(text)
    if not m:
        return None
    parts = [g for g in m.groups() if g is not None]
    # Pad to 3 components so 8.5 == 8.5.0 compares correctly.
    return tuple(int(p) for p in parts) + (0,) * (3 - len(parts))


def cmp_versions(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    return (a > b) - (a < b)


def binary_version(binary: str) -> str | None:
    """Ask a binary for its version. Many tools exit nonzero for --version, or
    print to stderr, or need a different flag; try the common ones in turn."""
    attempts = ([binary, "version", "--version"], [binary, "--version"], [binary, "-version"], [binary, "-V"], [binary, "-v"])
    for argv in attempts:
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        blob = f"{proc.stdout}\n{proc.stderr}"
        v = parse_version(blob)
        if v is not None:
            return ".".join(str(x) for x in v)
    return None


def python_ok(actual: tuple[int, int], spec: str) -> tuple[bool, str]:
    bounds = [parse_version(p) for p in spec.split(",") if p.strip()]
    for bound, raw in zip(bounds, [p.strip() for p in spec.split(",") if p.strip()]):
        if bound is None:
            continue
        cur = (actual[0], actual[1], 0)
        if raw.startswith(">=") and cmp_versions(cur, bound) < 0:
            return False, f"{actual[0]}.{actual[1]} < {raw}"
        if raw.startswith("<=") and cmp_versions(cur, bound) > 0:
            return False, f"{actual[0]}.{actual[1]} > {raw}"
        if raw.startswith("<") and not raw.startswith("<=") and cmp_versions(cur, bound) >= 0:
            return False, f"{actual[0]}.{actual[1]} >= {raw}"
        if raw.startswith(">") and not raw.startswith(">=") and cmp_versions(cur, bound) <= 0:
            return False, f"{actual[0]}.{actual[1]} <= {raw}"
    return True, f"{actual[0]}.{actual[1]}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate installed deps against the ops manifest.")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--required-only", action="store_true")
    ap.add_argument("--feature", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    manifest_path = Path(args.manifest)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"FAIL cannot read manifest {manifest_path}: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"FAIL manifest is not valid JSON: {exc}", file=sys.stderr)
        return 2

    rows: list[dict[str, object]] = []
    failures = 0
    warnings = 0

    def add(level: str, name: str, detail: str, feature: str = "") -> None:
        nonlocal failures, warnings
        rows.append({"level": level, "name": name, "detail": detail, "feature": feature})
        if level == "FAIL":
            failures += 1
        elif level == "WARN":
            warnings += 1

    # --- python -------------------------------------------------------------
    py = sys.version_info
    spec = manifest.get("python", "")
    if spec:
        good, detail = python_ok((py.major, py.minor), spec)
        if good:
            add("OK", "python", f"{detail} (spec {spec})")
        else:
            add("FAIL", "python", f"{detail} (spec {spec})")

    # --- binaries -----------------------------------------------------------
    for name, meta in (manifest.get("binaries") or {}).items():
        meta = meta or {}
        feature = str(meta.get("feature", ""))
        required = bool(meta.get("required", False))
        if args.feature and feature != args.feature:
            continue
        if args.required_only and not required:
            continue
        path = shutil.which(name)
        if not path:
            if required:
                add("FAIL", name, "not installed (required)", feature)
            else:
                add("WARN", name, f"not installed (feature '{feature}' not enabled)", feature)
            continue
        # python3 answers "--version" with "Python 3.11.2", but some shims answer
        # "3" or print nothing useful — for interpreters use sys.version_info.
        if name == "python3":
            found = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        else:
            found = binary_version(name)
        floor_raw = str(meta.get("min", ""))
        floor = parse_version(floor_raw)
        if found is None:
            add("WARN", name, f"version unknown (found at {path})", feature)
            continue
        if floor is not None:
            fv = parse_version(found)
            # Some tools print a build date or an unrelated number first; when the
            # primary floor fails, accept the declared fallback floor if it passes.
            fallback = parse_version(str(meta.get("fallback", ""))) if meta.get("fallback") else None
            if fv is not None and cmp_versions(fv, floor) < 0:
                if fallback is not None and fv is not None and cmp_versions(fv, fallback) >= 0:
                    add("OK", name, f"{found} (below {floor_raw}, above documented fallback)", feature)
                    continue
                if required:
                    add("FAIL", name, f"{found} < required {floor_raw}", feature)
                else:
                    add("WARN", name, f"{found} < expected {floor_raw}", feature)
                continue
        add("OK", name, found, feature)

    # --- pip (only meaningful inside the Celina venv) -----------------------
    pip_specs = manifest.get("pip") or {}
    if pip_specs and not args.required_only:
        for pkg, spec in pip_specs.items():
            try:
                from importlib.metadata import version as dist_version

                add("OK", f"pip:{pkg}", f"{dist_version(pkg)} (needs {spec})")
            except Exception:
                add("WARN", f"pip:{pkg}", f"not installed in this interpreter (needs {spec})")

    # --- output -------------------------------------------------------------
    if args.json:
        print(json.dumps({"failures": failures, "warnings": warnings,
                          "python": f"{py.major}.{py.minor}.{py.micro}", "results": rows}, indent=2))
    else:
        for r in rows:
            lvl = str(r["level"])
            colour = {"OK": "\033[32m", "WARN": "\033[33m", "FAIL": "\033[31m"}.get(lvl, "")
            reset = "\033[0m" if sys.stdout.isatty() else ""
            if not sys.stdout.isatty():
                colour = ""
            feat = f" [{r['feature']}]" if r.get("feature") else ""
            print(f"{colour}{lvl:<4}{reset} {str(r['name']):<18} {r['detail']}{feat}")
        print(f"\ncheck_deps: {failures} failure(s), {warnings} warning(s)")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
