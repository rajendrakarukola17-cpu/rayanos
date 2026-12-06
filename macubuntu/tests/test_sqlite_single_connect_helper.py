"""Every writable SQLite connection must go through the shared helper.

`sqlite_utils.init_production_db()` is the one place that sets
`journal_mode=WAL` + `synchronous=NORMAL` + a 30s busy timeout. SQLite's own
defaults (rollback journalling, no busy handling, `synchronous=FULL`) are tuned
for a single process; Celina runs the daemon, the proactive observer, the L7
patcher, the planner and the island UI against the same files, and the failure
mode under that concurrency is `database is locked` -- which callers tend to
catch and swallow, so data is silently dropped.

A raw `sqlite3.connect()` reaching a file that another process writes is
therefore a defect, not a style preference. This test enumerates them.

Two deliberate exclusions, both of which the helper itself documents:

* **Read-only handles.** `sqlite3.connect(..., uri=True)` with `mode=ro` cannot
  change journal mode, and `PRAGMA journal_mode=WAL` raises on such a handle.
  Read-only connections are fine and are not flagged.
* **`:memory:` databases.** WAL does not exist for them.

Anything else must use the helper. If you believe a new exception is genuine,
add it to `_ALLOWED` *with a reason* -- the allowlist is the audit trail.
"""

from __future__ import annotations

import ast
import pathlib

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_PKG_DIR = _REPO_ROOT / "macubuntu" / "features" / "celina" / "celina_pkg"
_TOOLS_DIR = _REPO_ROOT / "macubuntu" / "features" / "celina" / "tools"

#: (relative path, why this raw connect is allowed)
_ALLOWED: dict[str, str] = {
    # sqlite_utils.py *is* the helper; it must call sqlite3.connect directly.
    "celina_pkg/sqlite_utils.py": "the helper itself",
}

#: Directories scanned for raw connects.
_SCAN_DIRS = [_PKG_DIR, _TOOLS_DIR]

#: The modules this change migrated. These are enforced outright: any raw
#: writable connect reappearing here fails the test.
_ENFORCED = frozenset(
    {
        "celina_pkg/l0_cache.py",
        "celina_pkg/gear0.py",
        "celina_pkg/app_intents.py",
        "celina_pkg/db_migration.py",
        "celina_pkg/state_ops.py",
    }
)

#: Everything else that still opens a writable handle directly, counted on
#: 2026-12-07 against main @ c46ed87. This is a RATCHET, not an allowlist: the
#: numbers may only go down. It exists because the true count was 51 across 25
#: modules -- far wider than the "7 modules" AUDIT_SQLITE.md named -- and
#: migrating them all in one data-integrity PR would be neither reviewable nor
#: safe. Lower a module's number as it is migrated; never raise one.
#:
#: Note `gear0.py` and `app_intents.py`/`db_migration.py`/`state_ops.py` are NOT
#: here: they are already correct (migrated by the helper, or their remaining
#: connects are read-only `mode=ro` URIs, which the helper itself excludes).
_UNMIGRATED_BASELINE: dict[str, int] = {
    "celina_pkg/bitemporal_kg.py": 1,
    "celina_pkg/cache.py": 2,
    "celina_pkg/gear0_brain.py": 1,
    "celina_pkg/gear0_contacts.py": 1,
    "celina_pkg/gear0_context.py": 1,
    "celina_pkg/gear0_graph.py": 1,
    "celina_pkg/gear0_ledger.py": 1,
    "celina_pkg/gear0_lists.py": 1,
    "celina_pkg/gear0_memory.py": 1,
    "celina_pkg/gear0_routines.py": 1,
    "celina_pkg/gear0_storage.py": 3,
    "celina_pkg/graph_store.py": 9,
    "celina_pkg/kg_promoter.py": 2,
    "celina_pkg/macos_glue.py": 1,
    "celina_pkg/memory.py": 2,
    "celina_pkg/memory_tiers.py": 2,
    "celina_pkg/planner/task_graph.py": 1,
    "celina_pkg/plugins/habit_engine.py": 1,
    "celina_pkg/plugins/self_heal.py": 4,
    "celina_pkg/self_model.py": 7,
    "celina_pkg/selfimprove/l4/store.py": 1,
    "celina_pkg/spotlight_index.py": 1,
    "celina_pkg/telemetry.py": 4,
    "tools/bench_latency.py": 1,
    "tools/test_critical_a_b.py": 1,
}


def _is_read_only(call: ast.Call) -> bool:
    """True for `sqlite3.connect(..., uri=True)` forms carrying `mode=ro`.

    The first positional argument is inspected for a read-only marker; the
    codebase spells these `f"file:{path}?mode=ro"` or `path.as_uri() + "?mode=ro"`.
    """
    for node in ast.walk(call):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if "mode=ro" in value or "immutable=1" in value:
                return True
            if value == ":memory:" or value.startswith("file::memory:"):
                return True
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    if "mode=ro" in part.value or "immutable=1" in part.value:
                        return True
        if isinstance(node, ast.BinOp) and isinstance(node.right, ast.Constant):
            if isinstance(node.right.value, str) and "mode=ro" in node.right.value:
                return True
    return False


def _module_string_literals(tree: ast.Module) -> dict[str, str]:
    """Map local variable name -> a string literal that was assigned to it.

    Both real read-only opens in this codebase bind the URI to a name first:

        source_uri = source.absolute().as_uri() + "?mode=ro"
        uri = f"file:{quote(str(src_db))}?mode=ro"

    so matching only inline literals flags correct code. This resolves one level
    of assignment, which is enough to see the `?mode=ro` and no further.
    """
    mapped: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            parts: list[str] = []
            for sub in ast.walk(node.value):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    parts.append(sub.value)
            if parts:
                mapped[target.id] = "".join(parts)
    return mapped


def _is_read_only(call: ast.Call, literals: dict[str, str] | None = None) -> bool:
    """True for connects that cannot change journal mode (read-only / :memory:)."""
    for node in ast.walk(call):
        if isinstance(node, ast.Name) and literals and node.id in literals:
            value = literals[node.id]
            if "mode=ro" in value or "immutable=1" in value:
                return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if "mode=ro" in value or "immutable=1" in value:
                return True
            if value == ":memory:" or value.startswith("file::memory:"):
                return True
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    if "mode=ro" in part.value or "immutable=1" in part.value:
                        return True
        if isinstance(node, ast.BinOp) and isinstance(node.right, ast.Constant):
            if isinstance(node.right.value, str) and "mode=ro" in node.right.value:
                return True
    return False


def _raw_connects(path: pathlib.Path) -> list[tuple[int, str]]:
    """Return [(lineno, source_line)] for raw sqlite3.connect() calls in *path*."""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines()
    literals = _module_string_literals(tree)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_raw = (
            isinstance(func, ast.Attribute)
            and func.attr == "connect"
            and isinstance(func.value, ast.Name)
            and func.value.id == "sqlite3"
        )
        if not is_raw:
            continue
        if _is_read_only(node, literals):
            continue
        lineno = node.lineno
        src = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ""
        found.append((lineno, src))
    return found


def _scan() -> dict[str, list[str]]:
    """Return {relative module: [offender descriptions]}."""
    found: dict[str, list[str]] = {}
    for directory in _SCAN_DIRS:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.py")):
            rel = path.relative_to(_REPO_ROOT / "macubuntu" / "features" / "celina").as_posix()
            if rel in _ALLOWED:
                continue
            hits = _raw_connects(path)
            if hits:
                found[rel] = [f"{rel}:{lineno}: {src}" for lineno, src in hits]
    return found


def test_no_new_writable_sqlite_connect_bypasses_the_helper() -> None:
    """No module may acquire a new raw writable connect, and counts only fall."""
    found = _scan()

    grew = {
        rel: (len(hits), _UNMIGRATED_BASELINE.get(rel, 0))
        for rel, hits in found.items()
        if len(hits) > _UNMIGRATED_BASELINE.get(rel, 0)
    }
    assert not grew, (
        "new raw sqlite3.connect() on a writable database — route it through "
        "celina_pkg.sqlite_utils.init_production_db() so WAL, synchronous=NORMAL "
        "and the busy timeout apply. Without them a concurrent process raises "
        "'database is locked', callers swallow it, and rows vanish silently.\n"
        "module: count (baseline)\n  "
        + "\n  ".join(f"{m}: {c} ({b})" for m, (c, b) in sorted(grew.items()))
    )


def test_migrated_modules_open_no_raw_writable_handle() -> None:
    """The modules this change fixed are enforced outright."""
    found = _scan()
    bad = [hit for rel in _ENFORCED for hit in found.get(rel, [])]
    assert not bad, (
        "a migrated module went back to a raw writable sqlite3.connect(); use "
        "init_production_db():\n  " + "\n  ".join(bad)
    )


def test_the_helper_is_not_silently_neutered() -> None:
    """Guard the guard: the pragmas must still be there."""
    src = (_PKG_DIR / "sqlite_utils.py").read_text(encoding="utf-8")
    assert "PRAGMA journal_mode=WAL" in src, "WAL pragma removed from the helper"
    assert "PRAGMA synchronous=NORMAL" in src, "synchronous pragma removed from the helper"
    assert "DEFAULT_BUSY_TIMEOUT_SECONDS" in src, "busy timeout knob removed from the helper"
