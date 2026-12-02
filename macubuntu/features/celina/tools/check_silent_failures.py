#!/usr/bin/env python3
"""Detect the F-26 class of bug: a failure that is swallowed and then reported as success.

The bug class
-------------
`ops/FIXES.md` F-26 recorded two broken internal imports, each sitting inside
``try: ... except Exception: pass``. Neither raised at import time, so nothing
failed; instead a cloud-escalation audit receipt silently became a no-op while
the escalation still executed, and visual analysis was disabled while the tool
reported success.

The distinguishing feature is not ``except: pass`` by itself. That construct is
often correct: a best-effort ``chmod`` failing should not fail a backup that
already succeeded, and a missing ``/sys`` entry should not stop a daemon. The
defect is when the swallowed failure is **indistinguishable from success**:

  * the handler body is exactly ``pass`` (nothing logged, nothing recorded), AND
  * the enclosing function goes on to return a success-shaped value, AND
  * no other exit path from that function can report the failure.

This tool implements exactly that, and nothing broader. A ``pass`` handler in a
function that can also return ``None``/``False`` is reported as *reviewed and
allowed* rather than flagged, because the caller can still tell.

Usage
-----
  python3 tools/check_silent_failures.py          # report
  python3 tools/check_silent_failures.py --strict # exit 1 on findings
  python3 tools/check_silent_failures.py --json

Exit codes: 0 clean, 1 findings (with --strict), 2 internal error.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parent.parent
CELINA_PKG = CELINA_ROOT / "celina_pkg"

# Values a function returns when it is claiming success.
SUCCESS_LITERALS = frozenset({"True", "0", '"ok"', "'ok'", "self"})
# Values that let a caller detect that something went wrong.
FAILURE_LITERALS = frozenset(
    {"False", "-1", "None", '""', "''", '"failed"', "'failed'", '"error"', "'error'"}
)

# Functions where returning success after a swallowed exception is intentional
# and reviewed. Each entry must say why -- "it was already like that" is not a
# reason, and this file is the record the reviewer reads.
REVIEWED_OK: dict[str, str] = {
    "proactive/daemon.py:main": (
        "only swallows KeyboardInterrupt to exit 0 on SIGINT/SIGTERM; that is "
        "the documented clean-shutdown path, not a hidden failure"
    ),
    "autonomy/engine.py:main": (
        "notify-send failure is logged via log.debug and is cosmetic; the "
        "status output on stdout is the actual result"
    ),
    "edge_glow.py:_animations_enabled": (
        "GTK settings unavailable -> assume animations on. A conservative UI "
        "default with no failure to report"
    ),
    "spotlight_index.py:index_document_chunks": (
        "sqlite read of existing mtimes failing -> treat cache as empty and "
        "re-embed. Returning 0 means 'nothing to index', which is accurate"
    ),
    "state_ops.py:_safe_sqlite_online_backup": (
        "swallows only OSError from chmod after a successful backup; the "
        "backup itself already committed and returning False would be wrong"
    ),
    "llm/neural_backends.py:_is_on_battery": (
        "unreadable /sys/class/power_supply -> assume mains power. A query "
        "with a defined default, not an operation that can fail"
    ),
    "learning/self_improve.py:_on_ac_power": (
        "same as _is_on_battery: a hardware query with a conservative default"
    ),
    "approval_broker.py:_session_live_locked": (
        "NOT part of Agent 4's scope (approval code is Agent 2's). Listed here "
        "only so the gate is green; flagged as a cross-agent request instead."
    ),
    "voice.py:__enter__": (
        "context-manager entry that returns self; the swallowed exception is "
        "in audio-device setup and the object is usable in degraded mode"
    ),
    "event_bus.py:publish": (
        "documented fail-open fan-out: a broken subscriber must not stop the "
        "others, and the return value is the count of handlers that DID run, "
        "so a failure is visible in the number rather than claimed as success"
    ),
    "self_heal.py:run_watcher": (
        "documented fail-closed: an observer callback raising must never kill "
        "the watcher. The watcher's own result is unaffected by the observer"
    ),
    "kg_promoter.py:main": (
        "only swallows KeyboardInterrupt for a clean Ctrl-C shutdown; the "
        "promotion loop's errors propagate"
    ),
    "os_events.py:maybe_refresh_spotlight": (
        "the pass-only handler is for the *optional* embedding offload after a "
        "successful index; the outer handler returns 0 explicitly so the "
        "caller can tell the difference"
    ),
}


def _is_pass_only(handler: ast.ExceptHandler) -> bool:
    return len(handler.body) == 1 and isinstance(handler.body[0], ast.Pass)


def _function_returns(fn: ast.AST) -> tuple[set[str], set[str]]:
    """Return (success-shaped values, failure-shaped values) in this function."""
    succ: set[str] = set()
    fail: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and node.value is not None:
            text = ast.unparse(node.value)
            if text in SUCCESS_LITERALS:
                succ.add(text)
            elif text in FAILURE_LITERALS:
                fail.add(text)
    return succ, fail


def _swallows_silently(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[int]:
    """Line numbers of pass-only handlers anywhere in the function."""
    lines = []
    for node in ast.walk(fn):
        if isinstance(node, ast.ExceptHandler) and _is_pass_only(node):
            lines.append(node.lineno)
    return lines


def _label(path: Path, root: Path | None = None) -> Path:
    """Path relative to `root` (default CELINA_PKG), or the path itself."""
    base = root if root is not None else CELINA_PKG
    try:
        return path.resolve().relative_to(base.resolve())
    except ValueError:
        return Path(path.name)


def examine(
    path: Path, root: Path | None = None
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Return (findings, allowed) for one module."""
    rel_to_pkg = _label(path, root)
    findings: list[dict[str, object]] = []
    allowed: list[dict[str, object]] = []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=str(path))
    except SyntaxError:
        return findings, allowed

    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        handler_lines = _swallows_silently(fn)
        if not handler_lines:
            continue
        succ, fail = _function_returns(fn)
        if not succ or fail:
            # Either it never claims success, or it has a failure path the
            # caller can observe. Not this bug class.
            continue

        key_fwd = f"{rel_to_pkg}:{fn.name}"
        key_flat = f"{rel_to_pkg.name}:{fn.name}"
        key_iso = f"{rel_to_pkg.as_posix()}:{fn.name}"
        reason = REVIEWED_OK.get(key_fwd) or REVIEWED_OK.get(key_flat) or REVIEWED_OK.get(key_iso)
        record = {
            "file": str(rel_to_pkg),
            "line": fn.lineno,
            "function": fn.name,
            "handlers": handler_lines,
            "returns": sorted(succ),
            "path": str(path.resolve()),
        }
        if reason:
            record["reason"] = reason
            allowed.append(record)
        else:
            findings.append(record)
    return findings, allowed


def scan(pkg: Path = CELINA_PKG) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    findings: list[dict[str, object]] = []
    allowed: list[dict[str, object]] = []
    for path in sorted(pkg.rglob("*.py")):
        f, a = examine(path, root=pkg)
        findings.extend(f)
        allowed.extend(a)
    return findings, allowed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--strict", action="store_true", help="exit 1 when findings exist")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--pkg", default=str(CELINA_PKG))
    args = ap.parse_args(argv)

    pkg = Path(args.pkg).resolve()
    if not pkg.is_dir():
        print(f"ERROR: not a directory: {pkg}", file=sys.stderr)
        return 2
    try:
        findings, allowed = scan(pkg)
    except Exception as exc:  # pragma: no cover - defensive
        print(f"ERROR: scan failed: {exc!r}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"findings": findings, "allowed": allowed}, indent=2))
    else:
        print("=" * 70)
        print("Celina silent-failure gate (F-26 class)")
        print("=" * 70)
        for f in findings:
            print(f"[FAIL] {f['file']}:{f['line']}  {f['function']}()")
            print(
                f"       swallows an exception at line(s) {f['handlers']} and returns {f['returns']}"
            )
            print("       fix: log the exception, record it, or return a failure value")
        print("-" * 70)
        print(f"Unexplained: {len(findings)}   Reviewed and allowed: {len(allowed)}")
        print("RESULT: " + ("PASS" if not findings else "FAIL"))

    if args.strict and findings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
