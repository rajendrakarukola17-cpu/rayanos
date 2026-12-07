#!/usr/bin/env python3
"""Tool integrity gate: schema == implementation == config == manifest, for all 106 tools.

The four places a tool is declared
----------------------------------
A tool exists only if all four agree. They are maintained by hand in different
files, so they drift:

  1. **schema**   -- `celina_pkg/tools/__init__.py` TOOL_SCHEMAS (what the model
                     is told the tool accepts)
  2. **impl**     -- the handler dispatch inside the tools package (what actually
                     runs when the model calls it)
  3. **config**   -- `config/celina-capabilities.json` (domain / tier / fs_scope /
                     network_egress / kernel_boundary)
  4. **manifest** -- `approval.TOOL_RISK_MAP` + `ALWAYS_RECONFIRM_TOOLS` (the
                     risk classification that decides whether approval is needed)

A tool present in (1) but missing from (2) is a tool the model can call that
does nothing. Present in (2) but missing from (1) is unreachable code holding a
capability. Present in neither (3) nor (4) is an unclassified capability -- the
case `stages/00-preflight.sh` catches in one direction only.

This tool reports a table and, with --strict, fails on any mismatch.

Usage
-----
  python3 tools/check_tool_parity.py            # full table
  python3 tools/check_tool_parity.py --strict   # exit 1 on any mismatch
  python3 tools/check_tool_parity.py --md       # markdown table for docs
  python3 tools/check_tool_parity.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parent.parent
TOOLS_PY = CELINA_ROOT / "celina_pkg" / "tools" / "__init__.py"
# Since the monolith split, TOOL_SCHEMAS and the dispatch maps live in
# celina_pkg/tools/router.py; the checker scans the whole tools package.
TOOLS_PKG = CELINA_ROOT / "celina_pkg" / "tools"


def _package_trees() -> list[ast.Module]:
    trees: list[ast.Module] = []
    for path in sorted(TOOLS_PKG.glob("*.py")):
        trees.append(ast.parse(path.read_text(encoding="utf-8", errors="replace")))
    return trees


CAPS_JSON = CELINA_ROOT / "config" / "celina-capabilities.json"
APPROVAL_PY = CELINA_ROOT / "celina_pkg" / "approval.py"

# Names that are risk-classified but deliberately not tools.
#
# Empty since `artemis_run_task` was reconciled upstream (commit 6f5bbc1,
# "reconcile artemis_run_task risk-map parity (106==106)"): the product decision
# was not to expose Android automation, so the entry was removed from
# TOOL_RISK_MAP rather than being excluded here. The set is kept so a future
# reviewed exception has a named place to live, and a test asserts it stays
# empty unless someone deliberately adds to it.
KNOWN_UNCLASSIFIED_RISK: frozenset[str] = frozenset()


def _literal(node: ast.AST) -> object:
    """Best-effort literal evaluation; returns a sentinel on failure."""
    try:
        return ast.literal_eval(node)
    except Exception:
        return "<dynamic>"


def _dict_keys(node: ast.AST) -> set[str]:
    """String keys of a dict literal, without evaluating the values.

    The values are things like `RiskLevel.READ_ONLY`, which literal_eval
    cannot handle -- but the keys are what the parity check needs.
    """
    if not isinstance(node, ast.Dict):
        return set()
    keys: set[str] = set()
    for k in node.keys:
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            keys.add(k.value)
    return keys


def _set_members(node: ast.AST) -> set[str]:
    """String members of a set literal, unwrapping `frozenset({...})`.

    Values are not evaluated (they may contain calls); only string constants
    are collected.
    """
    if isinstance(node, ast.Call) and node.args:
        node = node.args[0]
    elts: list[ast.expr] = []
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        elts = list(node.elts)
    return {e.value for e in elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}


def load_schemas() -> dict[str, dict[str, object]]:
    """{tool_name: full_schema_dict} from TOOL_SCHEMAS."""
    for tree in _package_trees():
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(isinstance(t, ast.Name) and t.id == "TOOL_SCHEMAS" for t in targets):
                    continue
                if not isinstance(node.value, ast.List):
                    return {}
                out: dict[str, dict[str, object]] = {}
                for item in node.value.elts:
                    if not isinstance(item, ast.Dict):
                        continue
                    name = None
                    # OpenAI tool schema: {"type": "function", "function": {"name": ...}}
                    for k, v in zip(item.keys, item.values, strict=False):
                        if (
                            isinstance(k, ast.Constant)
                            and k.value == "function"
                            and isinstance(v, ast.Dict)
                        ):
                            for fk, fv in zip(v.keys, v.values, strict=False):
                                if isinstance(fk, ast.Constant) and fk.value == "name":
                                    if isinstance(fv, ast.Constant) and isinstance(fv.value, str):
                                        name = fv.value
                        if isinstance(k, ast.Constant) and k.value == "name":
                            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                                name = name or v.value
                    if name:
                        out[name] = {"name": name}
                return out
    return {}


def load_handlers() -> set[str]:
    """Tool names `execute_tool` can actually dispatch.

    The dispatch is two module-level dicts, `_AUTO_TOOL_MAP` (tier-1) and
    `_APPROVAL_TOOL_MAP` (tier-2), both consulted by `execute_tool` through its
    `known_tool` check. Keys are collected without evaluating the values (they
    are function references).
    """
    found: set[str] = set()
    for tree in _package_trees():
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {t.id for t in targets if isinstance(t, ast.Name)}
                if names & {"_AUTO_TOOL_MAP", "_APPROVAL_TOOL_MAP"}:
                    found.update(_dict_keys(node.value))

    # `execute_tool` also dispatches a small hard-coded set that is not in either
    # map (`known_tool = ... or name in {"run_skill", "autonomous_gui_task"}`).
    # Collect string literals from set literals inside that function.
    for tree in _package_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "execute_tool":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Set):
                        found.update(_set_members(sub))
    return found


def load_capabilities() -> dict[str, dict[str, object]]:
    data = json.loads(CAPS_JSON.read_text(encoding="utf-8"))
    tools = data.get("tools", {})
    return tools if isinstance(tools, dict) else {}


def load_risk() -> tuple[set[str], set[str]]:
    """(TOOL_RISK_MAP keys, ALWAYS_RECONFIRM_TOOLS members)."""
    tree = ast.parse(APPROVAL_PY.read_text(encoding="utf-8", errors="replace"))
    risk: set[str] = set()
    reconfirm: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if not names:
                continue
            if "TOOL_RISK_MAP" in names:
                risk.update(_dict_keys(node.value))
            if "ALWAYS_RECONFIRM_TOOLS" in names:
                reconfirm.update(_set_members(node.value))
    return risk, reconfirm


def build_table() -> list[dict[str, object]]:
    schemas = load_schemas()
    handlers = load_handlers()
    caps = load_capabilities()
    risk, reconfirm = load_risk()

    all_names = (set(schemas) | set(caps) | set(risk)) - KNOWN_UNCLASSIFIED_RISK
    rows: list[dict[str, object]] = []
    for name in sorted(all_names):
        cap = caps.get(name) or {}
        has_schema = name in schemas
        in_risk = name in risk
        problems = []
        if not has_schema:
            problems.append("no schema")
        if not in_risk:
            problems.append("no risk class")
        if not cap:
            problems.append("no config entry")
        if has_schema and handlers and name not in handlers:
            problems.append("no handler")
        rows.append(
            {
                "tool": name,
                "schema": has_schema,
                "handler": (name in handlers) if handlers else None,
                "config": bool(cap),
                "risk": in_risk,
                "tier": cap.get("tier", "?"),
                "domain": cap.get("domain", "?"),
                "fs_scope": cap.get("fs_scope", "?"),
                "egress": cap.get("network_egress", "?"),
                "reconfirm": name in reconfirm,
                "problems": problems,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--md", action="store_true", help="markdown table")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rows = build_table()
    bad = [r for r in rows if r["problems"]]

    if args.json:
        print(json.dumps({"tools": rows, "problems": len(bad)}, indent=2))
    elif args.md:
        print("| Tool | Tier | Domain | Read/Write (fs_scope) | Egress | Reconfirm | Status |")
        print("| --- | --- | --- | --- | --- | --- | --- |")
        for r in rows:
            status = "ok" if not r["problems"] else ", ".join(r["problems"])
            print(
                f"| `{r['tool']}` | {r['tier']} | {r['domain']} | {r['fs_scope']} "
                f"| {r['egress']} | {'yes' if r['reconfirm'] else 'no'} | {status} |"
            )
    else:
        print("=" * 78)
        print("Celina tool integrity gate (schema / impl / config / manifest)")
        print("=" * 78)
        for r in bad:
            print(f"[FAIL] {r['tool']}: {', '.join(r['problems'])}")
        print("-" * 78)
        tiers: dict[str, int] = {}
        for r in rows:
            tiers[str(r["tier"])] = tiers.get(str(r["tier"]), 0) + 1
        print(f"Tools checked : {len(rows)}")
        print("By tier       : " + ", ".join(f"{k}={v}" for k, v in sorted(tiers.items())))
        print(f"Mismatched    : {len(bad)}")
        print("RESULT: " + ("PASS" if not bad else "FAIL"))

    if args.strict and bad:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
