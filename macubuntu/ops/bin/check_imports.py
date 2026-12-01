#!/usr/bin/env python3
"""Import-integrity gate for celina_pkg (F-27).

Two tiers, because "does every module import?" has two very different failure
modes and only one of them is the author's fault.

Tier 1 — static internal resolution (``--static``, the default, and the default
    in ``verify_layer.sh``).  Parses every file with ``ast`` and resolves every
    *celina-internal* import against the tree on disk.  No third-party packages
    are needed and none are imported, so this runs anywhere a 3.12 interpreter
    exists (3.12 is required because six modules use PEP 701 f-strings).
    **Tier 1 is never allowlistable.**  A missing internal module is always a
    defect in this repo, so there is nothing legitimate for an allowlist to
    excuse.  This is the tier that lands red.

Tier 2 — runtime import sweep (``--runtime``).  Actually imports every module
    under ``celina_pkg`` and classifies what fails.  A failure is excused only
    if ALL THREE hold:

      1. ``ops/import_allowlist.txt`` has a line for that exact module;
      2. the missing top-level module equals the dependency named in that
         line's comment;
      3. that dependency is genuinely *not installed* — if it IS installed and
         the module still fails, the allowlist entry has rotted and the gate
         fails rather than silently skipping.

    Condition 3 is the point.  An allowlist line is a claim ("this module needs
    X, which is optional and absent here"); the gate re-checks the claim against
    the real traceback every run, so a line cannot survive after the code stops
    matching it.  That is what stops an allowlist from decaying into a skip list.

Allowlist format (one line per module, ``#`` starts the comment)::

    module:celina_pkg.voice         # sounddevice (optional, not in CI image)

Usage:
    check_imports.py                     # tier 1 (static)
    check_imports.py --runtime           # tier 2 (needs the deps installed)
    check_imports.py --list-deps         # third-party top-level imports, for
                                         # maintaining the allowlist
    check_imports.py --static --json     # machine-readable

Exit: 0 clean · 1 violations · 2 bad invocation / no such tree
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PKG_ROOT = REPO_ROOT / "macubuntu" / "features" / "celina"
ALLOWLIST = REPO_ROOT / "macubuntu" / "ops" / "import_allowlist.txt"

# "No module named 'requests'" / "No module named 'celina_pkg.llm.evidence'"
MISSING_RE = re.compile(r"No module named '([^']+)'")


# --------------------------------------------------------------------------
# Module naming
# --------------------------------------------------------------------------
def module_name_for(path: Path) -> str:
    """celina_pkg/tools/web_watch.py -> celina_pkg.tools.web_watch

    A package's __init__.py takes the name of its directory.
    """
    rel = path.relative_to(PKG_ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def package_of(module: str, is_init: bool) -> str:
    """The package an import's ``level`` is relative to."""
    if is_init:
        return module
    return module.rpartition(".")[0] or module


def iter_sources() -> list[Path]:
    return sorted(
        p
        for p in PKG_ROOT.rglob("*.py")
        if "__pycache__" not in p.parts and p.is_file()
    )


# --------------------------------------------------------------------------
# Static resolution
# --------------------------------------------------------------------------
def classify_target(dotted: str) -> str:
    """Resolve a dotted celina_pkg path against the tree.

    Returns 'module' (a real .py), 'package' (a directory with __init__.py),
    'namespace' (a directory without __init__.py — importable, but a namespace
    package, which is a distinct and reportable state) or 'missing'.
    """
    rel = Path(*dotted.split("."))
    base = PKG_ROOT / rel
    if (base / "__init__.py").is_file():
        return "package"
    if base.with_suffix(".py").is_file():
        return "module"
    if base.is_dir():
        return "namespace"
    return "missing"


def absolute_import_targets(node: ast.ImportFrom, module: str, is_init: bool):
    """Yield (dotted_target, imported_names) for a relative ImportFrom."""
    pkg = package_of(module, is_init)
    base = pkg.split(".")
    # level=1 means "the package this module lives in"; each extra level strips one.
    strip = node.level - 1
    if strip > len(base):
        return None  # climbs above celina_pkg — unresolvable, report as such
    if strip:
        base = base[:-strip]
    if node.module:
        base = base + node.module.split(".")
    dotted = ".".join(base)
    names = [a.name for a in node.names if a.name != "*"]
    return dotted, names


def scan_static() -> tuple[list[dict], list[dict]]:
    """Return (violations, notes). A violation is a broken celina-internal import."""
    violations: list[dict] = []
    notes: list[dict] = []
    third_party: Counter[str] = Counter()
    stdlib = sys.stdlib_module_names

    for path in iter_sources():
        module = module_name_for(path)
        is_init = path.name == "__init__.py"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError as exc:
            violations.append(
                {
                    "kind": "syntax-error",
                    "file": str(path.relative_to(REPO_ROOT)),
                    "module": module,
                    "line": exc.lineno,
                    "detail": exc.msg,
                }
            )
            continue

        for node in ast.walk(tree):
            # `from .x import y` / `from ..x import y` / `from celina_pkg.x import y`
            if isinstance(node, ast.ImportFrom):
                if node.level:
                    resolved = absolute_import_targets(node, module, is_init)
                    if resolved is None:
                        violations.append(
                            {
                                "kind": "escapes-package",
                                "file": str(path.relative_to(REPO_ROOT)),
                                "module": module,
                                "line": node.lineno,
                                "detail": f"relative import level={node.level} climbs above celina_pkg",
                            }
                        )
                        continue
                    dotted, names = resolved
                    if not dotted.startswith("celina_pkg"):
                        continue
                    state = classify_target(dotted)
                    if state == "missing":
                        violations.append(
                            {
                                "kind": "missing-internal-module",
                                "file": str(path.relative_to(REPO_ROOT)),
                                "module": module,
                                "line": node.lineno,
                                "detail": f"cannot resolve {'.' * node.level}{node.module or ''}"
                                f" -> {dotted} (no .py, no package dir)",
                                "target": dotted,
                            }
                        )
                        continue
                    if state == "namespace":
                        notes.append(
                            {
                                "kind": "namespace-package",
                                "file": str(path.relative_to(REPO_ROOT)),
                                "module": module,
                                "line": node.lineno,
                                "detail": f"{dotted} has no __init__.py (namespace package)",
                                "target": dotted,
                            }
                        )
                    # `from pkg import mod` where mod is a submodule, not a name.
                    for name in names:
                        sub = f"{dotted}.{name}"
                        if classify_target(sub) != "missing":
                            continue
                        # `from pkg import name` resolves either to a submodule
                        # (ruled out above) or to a name the target binds at
                        # module level (a class, function, constant, re-export,
                        # or a TYPE_CHECKING import). Only the absence of both
                        # is a defect.
                        if name in _defined_names(dotted):
                            continue
                        violations.append(
                            {
                                "kind": "missing-submodule-or-name",
                                "file": str(path.relative_to(REPO_ROOT)),
                                "module": module,
                                "line": node.lineno,
                                "detail": f"{dotted} imports '{name}' but neither {sub} "
                                f"exists nor '{name}' is defined in {dotted}",
                                "target": sub,
                            }
                        )
                else:
                    root = (node.module or "").split(".")[0]
                    if root == "celina_pkg":
                        dotted = node.module
                        state = classify_target(dotted)
                        if state == "missing":
                            violations.append(
                                {
                                    "kind": "missing-internal-module",
                                    "file": str(path.relative_to(REPO_ROOT)),
                                    "module": module,
                                    "line": node.lineno,
                                    "detail": f"cannot resolve {dotted}",
                                    "target": dotted,
                                }
                            )
                    elif root and root not in stdlib and not root.startswith("_"):
                        third_party[root] += 1

            elif isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root == "celina_pkg":
                        state = classify_target(alias.name)
                        if state == "missing":
                            violations.append(
                                {
                                    "kind": "missing-internal-module",
                                    "file": str(path.relative_to(REPO_ROOT)),
                                    "module": module,
                                    "line": node.lineno,
                                    "detail": f"cannot resolve {alias.name}",
                                    "target": alias.name,
                                }
                            )
                    elif root not in stdlib and not root.startswith("_"):
                        third_party[root] += 1

    return violations, notes, third_party


def _defined_names(dotted: str) -> set[str]:
    """Names bound at module level by a package/module, for from-import checks."""
    names: set[str] = set()
    rel = Path(*dotted.split("."))
    base = PKG_ROOT / rel
    candidates = []
    if (base / "__init__.py").is_file():
        candidates.append(base / "__init__.py")
    if base.with_suffix(".py").is_file():
        candidates.append(base.with_suffix(".py"))
    for path in candidates:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    names.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.Try):
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.Import, ast.ImportFrom)):
                        for a in sub.names:
                            names.add(a.asname or a.name.split(".")[0])
    return names


# --------------------------------------------------------------------------
# Allowlist
# --------------------------------------------------------------------------
def load_allowlist() -> dict[str, str]:
    """module -> named optional dependency. The comment is mandatory."""
    entries: dict[str, str] = {}
    if not ALLOWLIST.is_file():
        return entries
    for lineno, raw in enumerate(ALLOWLIST.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head, _, comment = line.partition("#")
        head = head.strip()
        if not head.startswith("module:"):
            raise SystemExit(f"{ALLOWLIST}:{lineno}: expected 'module:<dotted>  # <dep> (reason)'")
        mod = head[len("module:") :].strip()
        dep = comment.strip().split()[0] if comment.strip() else ""
        if not dep:
            raise SystemExit(
                f"{ALLOWLIST}:{lineno}: {mod} has no named optional dependency.\n"
                "An allowlist line without a dependency name is a skip in disguise."
            )
        entries[mod] = dep.rstrip(",")
    return entries


# --------------------------------------------------------------------------
# Runtime sweep
# --------------------------------------------------------------------------
def import_one(module: str) -> tuple[str, str | None, str]:
    """Import one module in a fresh interpreter. -> (module, missing_top, stderr_tail)"""
    code = (
        "import importlib, sys\n"
        f"importlib.import_module({module!r})\n"
    )
    proc = subprocess.run(
        [sys.executable, "-P", "-c", code],
        capture_output=True,
        text=True,
        cwd=str(PKG_ROOT),
        env={**_env(), "PYTHONPATH": str(PKG_ROOT)},
    )
    if proc.returncode == 0:
        return module, None, ""
    err = proc.stderr.strip().splitlines()
    tail = err[-1] if err else ""
    m = MISSING_RE.search(proc.stderr)
    return module, (m.group(1) if m else ""), tail


def _env() -> dict[str, str]:
    import os

    return {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}


def scan_runtime(allow: dict[str, str]) -> list[dict]:
    modules = [module_name_for(p) for p in iter_sources()]
    violations: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(import_one, modules))

    for module, missing, tail in sorted(results):
        if missing is None:
            continue
        root = missing.split(".")[0]
        is_internal = missing.startswith("celina_pkg")
        named = allow.get(module)
        entry = {
            "module": module,
            "missing": missing,
            "detail": tail,
            "allowlisted": named,
        }

        if is_internal:
            entry["kind"] = "missing-internal-module"
            entry["hint"] = (
                "internal import failures are never allowlistable — fix the import"
            )
            violations.append(entry)
        elif named is None:
            entry["kind"] = "unallowlisted-dependency"
            entry["hint"] = (
                f"add to ops/import_allowlist.txt:\n"
                f"    module:{module}  # {root} (optional, not in CI image)"
            )
            violations.append(entry)
        elif named != root:
            entry["kind"] = "allowlist-mismatch"
            entry["hint"] = (
                f"allowlist says '{named}' but the real missing module is '{root}' "
                f"— update the line or fix the import"
            )
            violations.append(entry)
        elif importlib.util.find_spec(root) is not None:
            entry["kind"] = "stale-allowlist"
            entry["hint"] = (
                f"allowlisted for '{named}', and '{named}' IS importable here, "
                f"yet the module still fails — the excuse no longer matches the code"
            )
            violations.append(entry)
    return violations


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------
def report_static(violations: list[dict], notes: list[dict], third_party: Counter[str]) -> int:
    for note in notes:
        print(
            f"  note: {note['file']}:{note['line']} "
            f"{note['target']} is a namespace package (no __init__.py)",
            file=sys.stderr,
        )
    if not violations:
        print(f"imports: static OK ({len(iter_sources())} modules, "
              f"{sum(third_party.values())} third-party import statements)")
        return 0
    print(f"imports: {len(violations)} broken celina-internal import(s)\n", file=sys.stderr)
    for v in violations:
        print(f"  {v['file']}:{v.get('line')}  [{v['kind']}]", file=sys.stderr)
        print(f"      {v['detail']}", file=sys.stderr)
    print(
        "\nThese are internal imports. No allowlist can excuse them: either the"
        "\nmodule was deleted (delete the import and its callers), renamed"
        "\n(retarget the path), or was never written (implement it — do not stub it).",
        file=sys.stderr,
    )
    return 1


def report_runtime(violations: list[dict]) -> int:
    if not violations:
        print("imports: runtime sweep OK")
        return 0
    print(f"imports: {len(violations)} runtime import failure(s)\n", file=sys.stderr)
    for v in violations:
        print(f"  {v['module']}  [{v['kind']}]", file=sys.stderr)
        print(f"      {v['detail']}", file=sys.stderr)
        print(f"      -> {v['hint'].splitlines()[0]}", file=sys.stderr)
        for extra in v["hint"].splitlines()[1:]:
            print(f"      {extra}", file=sys.stderr)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="celina_pkg import-integrity gate (F-27)")
    ap.add_argument("--runtime", action="store_true", help="tier 2: import every module")
    ap.add_argument("--static", action="store_true", help="tier 1 (default)")
    ap.add_argument("--list-deps", action="store_true", help="print third-party imports")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    if not PKG_ROOT.is_dir():
        print(f"no such tree: {PKG_ROOT}", file=sys.stderr)
        return 2

    if sys.version_info < (3, 12):
        print(
            f"check_imports: needs Python >= 3.12 to parse this tree "
            f"(found {sys.version.split()[0]}); six modules use PEP 701 f-strings",
            file=sys.stderr,
        )
        return 2

    if args.list_deps:
        _, _, third_party = scan_static()
        for name, count in third_party.most_common():
            print(f"{count:4d}  {name}")
        return 0

    if args.runtime:
        allow = load_allowlist()
        violations = scan_runtime(allow)
        if args.json:
            print(json.dumps({"tier": "runtime", "violations": violations}, indent=2))
            return 1 if violations else 0
        return report_runtime(violations)

    violations, notes, third_party = scan_static()
    if args.json:
        print(json.dumps({"tier": "static", "violations": violations, "notes": notes}, indent=2))
        return 1 if violations else 0
    return report_static(violations, notes, third_party)


if __name__ == "__main__":
    sys.exit(main())
