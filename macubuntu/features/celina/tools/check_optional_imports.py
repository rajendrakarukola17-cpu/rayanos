#!/usr/bin/env python3
"""Optional-dependency import gate for the whole celina_pkg tree.

`tools/lint_lazy_imports.py` guards import *cost* for the 34 `gear0_*.py` and
`plugins/` modules (its TIER_A allowlist answers "is this fast enough to import
at boot"). It says nothing about the other ~210 modules, and it does not answer
the different question this tool asks:

    can the package still be imported when an OPTIONAL dependency is missing?

Those are orthogonal. `numpy` is fast to import and still optional; `gi` is slow
AND optional. Before this gate existed, `celina_pkg/island_ui.py` imported `gi`
unguarded at module scope, which meant the socket-IPC entry points
(`celina-island --toggle`, `--quit`, `--ask`, and the login-save helper) were
dead on any machine without PyGObject -- even though those paths never touch
GTK. That is the "one missing package kills the whole daemon" failure mode.

Rule enforced
-------------
For every module in ``celina_pkg/`` an import of a name in ``OPTIONAL_DEPS``
must be:

* **lazy** -- inside a function/class body (including ``__init__``); or
* **guarded** -- inside a ``try`` whose handlers cover ImportError (bare
  ``except:`` is not accepted, because it hides the diagnostic); or
* **declared core** -- the module is listed in ``CORE_DEP_BEARERS`` for that
  dependency, meaning the dependency is pinned in ``requirements.txt`` and a
  missing one is a genuine installation fault, not a degraded deployment.

Anything else fails the gate.

Usage
-----
  python3 tools/check_optional_imports.py            # human report
  python3 tools/check_optional_imports.py --json     # machine report
  python3 tools/check_optional_imports.py --strict   # exit 1 on any violation

Exit codes: 0 = clean, 1 = violations found (with --strict), 2 = internal error.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parent.parent
CELINA_PKG = CELINA_ROOT / "celina_pkg"

# Dependencies that are NOT guaranteed to be present on a target machine.
#
# `requests` is deliberately absent: it is pinned in requirements.txt, so a
# missing copy means the install is broken, not that a feature is degraded.
# Same for the other pinned core deps. Only genuinely optional things belong
# here -- apt-provided bindings, GPU/plugin extras, and platform-specifics.
OPTIONAL_DEPS: frozenset[str] = frozenset(
    {
        # apt-provided desktop bindings (python3-gi / gir1.2-*), never in pip
        "gi",
        # GPU / native inference back-ends installed only on capable hardware
        "torch",
        "transformers",
        "llama_cpp",
        "onnxruntime",
        "model2vec",
        "sqlite_vec",
        "cv2",
        # desktop / session integration that may be absent on a headless box
        "dbus",
        "pydbus",
        "tkinter",
        "PyQt5",
        "PyQt6",
        "PIL",
        # audio stack: only the voice feature needs it
        "sounddevice",
        "faster_whisper",
        "piper",
        # document formats: only the office feature needs them
        "pypdf",
        "docx",
        "openpyxl",
        "pptx",
        "odf",
        # platform-specific
        "wmi",
        "winreg",
        "AppKit",
        "objc",
    }
)

# Modules allowed to import an optional dependency unguarded at module scope.
# Each entry needs a reason, because "it was already there" is not one.
CORE_DEP_BEARERS: dict[str, dict[str, str]] = {}


def _optional_imports(node: ast.AST) -> list[tuple[str, int]]:
    """Return [(dep, lineno)] for module-level/relative imports of optional deps."""
    out: list[tuple[str, int]] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root in OPTIONAL_DEPS:
                out.append((root, node.lineno))
    elif isinstance(node, ast.ImportFrom):
        if node.level == 0 and node.module:
            root = node.module.split(".")[0]
            if root in OPTIONAL_DEPS:
                out.append((root, node.lineno))
    return out


def _handles_import_error(handler: ast.ExceptHandler) -> bool:
    """True when the handler catches ImportError (or ModuleNotFoundError)."""
    t = handler.type
    if t is None:  # bare `except:` -- rejected deliberately, see module docstring
        return False
    names: list[str] = []
    if isinstance(t, ast.Tuple):
        for el in t.elts:
            if isinstance(el, ast.Name):
                names.append(el.id)
            elif isinstance(el, ast.Attribute):
                names.append(el.attr)
    elif isinstance(t, ast.Name):
        names.append(t.id)
    elif isinstance(t, ast.Attribute):
        names.append(t.attr)
    return any(n in {"ImportError", "ModuleNotFoundError", "Exception"} for n in names)


def _guarded_try_spans(tree: ast.Module) -> list[tuple[int, int]]:
    """Line spans of `try` blocks whose handlers cover ImportError."""
    spans: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(_handles_import_error(h) for h in node.handlers):
            end = max(
                [getattr(n, "end_lineno", node.lineno) or node.lineno for n in ast.walk(node)]
            )
            spans.append((node.lineno, end))
    return spans


def _is_inside_function(tree: ast.Module, lineno: int) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", None) or start
            if start <= lineno <= end:
                return True
    return False


def _label(path: Path, root: Path | None = None) -> str:
    """Path relative to `root` (default CELINA_ROOT) when possible, else absolute."""
    base = root if root is not None else CELINA_ROOT
    try:
        return str(path.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(path)


def audit_module(path: Path, root: Path | None = None) -> list[dict[str, object]]:
    """Return violations for one module. Empty list means the module is clean."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=str(path))
    except SyntaxError as exc:
        return [
            {
                "file": _label(path, root),
                "line": exc.lineno or 0,
                "dep": "<syntax error>",
                "reason": f"could not parse: {exc.msg}",
            }
        ]

    rel = _label(path, root)
    allowed = CORE_DEP_BEARERS.get(rel, {})
    spans = _guarded_try_spans(tree)
    violations: list[dict[str, object]] = []

    for node in ast.walk(tree):
        for dep, lineno in _optional_imports(node):
            if dep in allowed:
                continue
            if _is_inside_function(tree, lineno):
                continue
            if any(lo <= lineno <= hi for lo, hi in spans):
                continue
            violations.append(
                {
                    "file": rel,
                    "line": lineno,
                    "dep": dep,
                    "reason": (
                        f"`{dep}` is optional but imported unguarded at module scope; "
                        "move it inside the function that needs it, or wrap it in "
                        "try/except ImportError"
                    ),
                }
            )
    return violations


def scan(pkg: Path = CELINA_PKG) -> list[dict[str, object]]:
    violations: list[dict[str, object]] = []
    for path in sorted(pkg.rglob("*.py")):
        violations.extend(audit_module(path, root=pkg.parent))
    return violations


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    ap.add_argument("--strict", action="store_true", help="exit 1 when violations exist")
    ap.add_argument("--pkg", default=str(CELINA_PKG), help="package root to scan")
    args = ap.parse_args(argv)

    pkg = Path(args.pkg).resolve()
    if not pkg.is_dir():
        print(f"ERROR: package root not found: {pkg}", file=sys.stderr)
        return 2

    try:
        violations = scan(pkg)
    except Exception as exc:  # pragma: no cover - defensive
        print(f"ERROR: scan failed: {exc!r}", file=sys.stderr)
        return 2

    modules = len(list(pkg.rglob("*.py")))

    if args.json:
        print(json.dumps({"modules": modules, "violations": violations}, indent=2))
    else:
        print("=" * 70)
        print("Celina optional-dependency import gate")
        print("=" * 70)
        for v in violations:
            print(f"[FAIL] {v['file']}:{v['line']}  {v['dep']}")
            print(f"       {v['reason']}")
        print("-" * 70)
        print(f"Modules scanned : {modules}")
        print(f"Optional deps   : {len(OPTIONAL_DEPS)}")
        print(f"Violations      : {len(violations)}")
        print("RESULT: " + ("PASS" if not violations else "FAIL"))

    if args.strict and violations:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
