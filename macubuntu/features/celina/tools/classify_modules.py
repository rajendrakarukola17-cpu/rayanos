#!/usr/bin/env python3
"""Classify every celina_pkg module as core / optional / experimental.

Why this exists
---------------
`celina_pkg` is 245 modules with no written statement of which are load-bearing
for the daemon and which are add-ons. That ambiguity is what lets an
experimental subsystem quietly become a hard dependency of startup: nothing
fails when it does, because nobody declared the boundary in the first place.

This tool derives the classification from the import graph and the tree layout
(so it cannot drift from the code the way a hand-maintained table does), then
writes:

  * ``docs/architecture/CELINA_MODULES.md``   -- for humans
  * ``docs/architecture/modules.manifest.json`` -- for the boundary test

Classification rules (first match wins)
---------------------------------------
1. **experimental** -- lives under a known experimental subtree (``selfimprove``,
   ``autonomy``, ``artemis``, ``neural``, ``proactive``, ``planner``,
   ``learning``, ``plugins``) or is a ``gear0_*`` module.
2. **core** -- anything reachable from the daemon entry points
   (``celina_pkg.dbus_service``, ``celina_pkg.router``, ``celina_pkg.cli_bridge``)
   without passing through an experimental module.
3. **optional** -- everything else: reachable only from a feature entry point
   (voice, docs, spotlight, island UI, boost, ...) and safe to be absent.

Usage
-----
  python3 tools/classify_modules.py            # regenerate both artefacts
  python3 tools/classify_modules.py --check    # verify they are up to date
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parent.parent
CELINA_PKG = CELINA_ROOT / "celina_pkg"
OUT_DIR = CELINA_ROOT.parent.parent / "docs" / "architecture"

# Subtrees that are experimental by fiat: default-off, and must never be
# imported at module scope by a core module.
EXPERIMENTAL_PREFIXES = (
    "celina_pkg.selfimprove",
    "celina_pkg.autonomy",
    "celina_pkg.neural",
    "celina_pkg.proactive",
    "celina_pkg.planner",
    "celina_pkg.learning",
    "celina_pkg.plugins",
    # Artemis is a single module (artemis_bridge.py), not a package, so it is
    # listed explicitly rather than as a subtree.
    "celina_pkg.artemis_bridge",
)

# Daemon entry points: whatever these reach is, by definition, load-bearing.
CORE_ROOTS = (
    "celina_pkg.dbus_service",
    "celina_pkg.router",
    "celina_pkg.cli_bridge",
)


def module_name(path: Path) -> str:
    rel = path.relative_to(CELINA_ROOT).with_suffix("")
    parts = rel.parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve_relative(node: ast.ImportFrom, mod: str, is_pkg: bool) -> str | None:
    """Best-effort resolution of a relative `from .. import x` onto a module name."""
    if node.level == 0:
        return node.module
    base = mod if is_pkg else mod.rsplit(".", 1)[0]
    parts = base.split(".")
    up = node.level - 1
    if up >= len(parts):
        return None
    stem = parts[: len(parts) - up]
    if node.module:
        stem = [*stem, *node.module.split(".")]
    return ".".join(stem)


def _enclosing_function_linenos(tree: ast.Module) -> list[tuple[int, int]]:
    """Line spans of every function/method body in the module."""
    spans: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = getattr(node, "end_lineno", None) or start
            spans.append((start, end))
    return spans


def build_graph() -> tuple[dict[str, set[str]], set[tuple[str, str]]]:
    """Return (all-edges graph, module-scope-only edges).

    The distinction matters enormously for the boundary rule. A lazy
    ``from .planner.task_graph import TaskGraph`` inside a handler costs nothing
    until that handler runs, so it degrades per-feature. The same import at
    module scope runs on every daemon start and makes the experimental subtree a
    hard load-time dependency.
    """
    graph: dict[str, set[str]] = {}
    eager: set[tuple[str, str]] = set()
    for path in sorted(CELINA_PKG.rglob("*.py")):
        mod = module_name(path)
        is_pkg = path.name == "__init__.py"
        deps: set[str] = set()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            graph[mod] = deps
            continue
        spans = _enclosing_function_linenos(tree)
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.ImportFrom):
                target = _resolve_relative(node, mod, is_pkg)
                if target and target.startswith("celina_pkg"):
                    targets.append(target)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("celina_pkg"):
                        targets.append(alias.name)
            for target in targets:
                deps.add(target)
                lineno = node.lineno
                if not any(lo <= lineno <= hi for lo, hi in spans):
                    eager.add((mod, target))
        graph[mod] = deps
    return graph, eager


def is_experimental(mod: str) -> bool:
    if mod.startswith(EXPERIMENTAL_PREFIXES):
        return True
    return mod.rsplit(".", 1)[-1].startswith("gear0_")


def classify(graph: dict[str, set[str]]) -> dict[str, str]:
    """Return {module: 'core'|'optional'|'experimental'}."""
    result: dict[str, str] = {}
    for mod in graph:
        if is_experimental(mod):
            result[mod] = "experimental"

    # BFS from the daemon entry points, refusing to walk through experimental
    # modules: if core only reaches a module *via* an experimental one, that
    # module is not core on its own merits.
    reachable: set[str] = set()
    queue = [r for r in CORE_ROOTS if r in graph]
    while queue:
        cur = queue.pop()
        if cur in reachable or result.get(cur) == "experimental":
            continue
        reachable.add(cur)
        for dep in graph.get(cur, ()):
            # Imports are recorded as module paths; strip attribute tails that
            # are actually names (e.g. `from .foo import bar` -> `celina_pkg.foo`).
            for candidate in (dep, dep.rsplit(".", 1)[0]):
                if candidate in graph and candidate not in reachable:
                    queue.append(candidate)

    for mod in graph:
        if mod in result:
            continue
        result[mod] = "core" if mod in reachable else "optional"
    return result


def build_manifest() -> dict[str, object]:
    graph, eager = build_graph()
    classes = classify(graph)
    inbound: dict[str, int] = {m: 0 for m in graph}
    for _mod, deps in graph.items():
        for d in deps:
            if d in inbound:
                inbound[d] += 1

    core = sorted(m for m, c in classes.items() if c == "core")
    optional = sorted(m for m, c in classes.items() if c == "optional")
    experimental = sorted(m for m, c in classes.items() if c == "experimental")

    # Two separate lists, because they are very different problems:
    #   eager  -- evaluated on every daemon start. Must be zero.
    #   lazy   -- evaluated only in the handler that needs the feature. Legitimate,
    #             and the mechanism by which an experimental subsystem degrades
    #             to one feature instead of taking the daemon down.
    eager_violations = sorted(
        {
            f"{mod} -> {dep}"
            for (mod, dep) in eager
            if classes.get(mod) == "core" and classes.get(dep) == "experimental"
        }
    )
    lazy_edges = sorted(
        {
            f"{mod} -> {dep}"
            for mod, deps in graph.items()
            if classes.get(mod) == "core"
            for dep in deps
            if classes.get(dep) == "experimental"
        }
        - set(eager_violations)
    )

    return {
        "schema_version": 1,
        "generated_by": "tools/classify_modules.py",
        "package": "celina_pkg",
        "root": str(CELINA_PKG.relative_to(CELINA_ROOT.parent.parent)),
        "counts": {
            "total": len(graph),
            "core": len(core),
            "optional": len(optional),
            "experimental": len(experimental),
        },
        "core_roots": list(CORE_ROOTS),
        "experimental_prefixes": list(EXPERIMENTAL_PREFIXES),
        "modules": {m: {"class": classes[m], "inbound": inbound.get(m, 0)} for m in sorted(graph)},
        "boundary_violations": eager_violations,
        "lazy_cross_boundary_edges": lazy_edges,
    }


def render_markdown(manifest: dict[str, object]) -> str:
    mods: dict[str, dict[str, object]] = manifest["modules"]  # type: ignore[assignment]
    counts: dict[str, int] = manifest["counts"]  # type: ignore[assignment]
    lines = [
        "# Celina module map (`celina_pkg`)",
        "",
        "> Generated by `macubuntu/features/celina/tools/classify_modules.py`.",
        "> Do not edit by hand: run the tool and commit the result. A test",
        "> (`tests/test_module_boundaries.py`) fails when this file and the",
        "> tree disagree, and when a core module imports an experimental one.",
        "",
        "## Why this file exists",
        "",
        f"`celina_pkg` is {counts['total']} modules. Nothing said which of them the",
        "daemon actually needs. Without that, an experimental subsystem can become a",
        "hard dependency of startup and no test notices.",
        "",
        "## Classification",
        "",
        "| Class | Count | Meaning |",
        "| --- | --- | --- |",
        f"| core | {counts['core']} | reachable from a daemon entry point without",
        " passing through an experimental module |",
        f"| optional | {counts['optional']} | only reachable from a feature entry point;",
        " safe to be absent |",
        f"| experimental | {counts['experimental']} | default-off subsystem |",
        "",
        "Daemon entry points: " + ", ".join(f"`{r}`" for r in manifest["core_roots"]) + ".",
        "",
        "Experimental subtrees: "
        + ", ".join(f"`{p}`" for p in manifest["experimental_prefixes"])
        + ", plus `gear0_*`.",
        "",
        "## Boundary invariant",
        "",
        "**No core module may import an experimental module at module scope.**",
        "",
        "Current violations: "
        + (
            f"**{len(manifest['boundary_violations'])}**"
            if manifest["boundary_violations"]
            else "**none**"
        ),
        "",
    ]
    if manifest["boundary_violations"]:
        lines += [f"- `{v}`" for v in manifest["boundary_violations"]]  # type: ignore[union-attr]
        lines.append("")

    lines += [
        "## Core modules",
        "",
        "Ordered by inbound imports (how much of the package depends on them).",
        "",
        "| Module | Inbound |",
        "| --- | --- |",
    ]
    core = [(m, d) for m, d in mods.items() if d["class"] == "core"]
    core.sort(key=lambda kv: (-int(kv[1]["inbound"]), kv[0]))  # type: ignore[arg-type]
    lines += [f"| `{m}` | {d['inbound']} |" for m, d in core]

    lines += [
        "",
        "## Experimental modules (default-off)",
        "",
        "<details><summary>expand</summary>",
        "",
    ]
    exp = sorted(m for m, d in mods.items() if d["class"] == "experimental")
    lines += [f"- `{m}`" for m in exp]
    lines += ["", "</details>", ""]

    lines += ["## Optional modules", "", "<details><summary>expand</summary>", ""]
    opt = [(m, d) for m, d in mods.items() if d["class"] == "optional"]
    opt.sort(key=lambda kv: (-int(kv[1]["inbound"]), kv[0]))  # type: ignore[arg-type]
    lines += [f"- `{m}` (inbound {d['inbound']})" for m, d in opt]
    lines += ["", "</details>", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--check", action="store_true", help="verify artefacts are current; do not write"
    )
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    args = ap.parse_args(argv)

    out = Path(args.out_dir)
    manifest = build_manifest()
    manifest_json = json.dumps(manifest, indent=2, sort_keys=False) + "\n"
    markdown = render_markdown(manifest)

    mpath = out / "modules.manifest.json"
    dpath = out / "CELINA_MODULES.md"

    if args.check:
        problems = []
        for path, expected in ((mpath, manifest_json), (dpath, markdown)):
            if not path.is_file():
                problems.append(f"missing: {path}")
            elif path.read_text(encoding="utf-8") != expected:
                problems.append(f"stale: {path}")
        for p in problems:
            print(f"[FAIL] {p}")
        if problems:
            print("Run: python3 tools/classify_modules.py")
            return 1
        print(f"[PASS] module map is current ({manifest['counts']['total']} modules)")
        return 0

    out.mkdir(parents=True, exist_ok=True)
    mpath.write_text(manifest_json, encoding="utf-8")
    dpath.write_text(markdown, encoding="utf-8")
    c = manifest["counts"]
    print(
        f"wrote {mpath} and {dpath}\n"
        f"  total={c['total']} core={c['core']} optional={c['optional']} "
        f"experimental={c['experimental']}\n"
        f"  boundary violations: {len(manifest['boundary_violations'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
