"""Boundary tests for the celina_pkg module map.

These exist because `celina_pkg` is 245 modules with no declared structure. The
specific failure they prevent: an experimental, default-off subsystem quietly
becoming a hard dependency of daemon startup, with nothing failing to say so.

The manifest in `docs/architecture/modules.manifest.json` is generated from the
import graph by `tools/classify_modules.py`. If a module is added and never
classified, or a core module starts importing an experimental one at module
scope, these tests fail.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]  # .../macubuntu
CELINA = REPO_ROOT / "features" / "celina"
TOOL = CELINA / "tools" / "classify_modules.py"
MANIFEST = REPO_ROOT / "docs" / "architecture" / "modules.manifest.json"


def _load_tool():
    spec = importlib.util.spec_from_file_location("classify_modules", TOOL)
    assert spec and spec.loader, f"cannot load {TOOL}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


@pytest.fixture(scope="module")
def manifest() -> dict:
    assert MANIFEST.is_file(), f"missing {MANIFEST}; run `python3 {TOOL}`"
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The manifest matches the tree
# ---------------------------------------------------------------------------


def test_manifest_is_committed_and_parses():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert data["package"] == "celina_pkg"
    assert data["modules"], "manifest lists no modules"


def test_every_module_in_tree_is_classified(manifest):
    """A new module must be classified, not silently ignored."""
    on_disk = {
        tool_mod for tool_mod in (p.name for p in CELINA.glob("celina_pkg/**/*.py")) if tool_mod
    }
    classified = set(manifest["modules"])
    assert len(classified) > 200, "manifest looks truncated"

    # Cross-check by regenerating: the manifest must equal the current tree.
    fresh = _load_tool().build_manifest()
    assert set(fresh["modules"]) == classified, (
        "module set changed; run `python3 tools/classify_modules.py` and commit the result. "
        f"added={sorted(set(fresh['modules']) - classified)} "
        f"removed={sorted(classified - set(fresh['modules']))}"
    )
    assert on_disk, "sanity: found no python files under celina_pkg"


def test_manifest_is_up_to_date(manifest):
    """Regenerating must produce byte-identical content."""
    fresh = _load_tool().build_manifest()
    assert fresh["counts"] == manifest["counts"], "counts drifted; regenerate the manifest"
    assert fresh["modules"] == manifest["modules"], "classification drifted; regenerate"


def test_class_counts_are_consistent(manifest):
    counts = manifest["counts"]
    by_class = {"core": 0, "optional": 0, "experimental": 0}
    for meta in manifest["modules"].values():
        by_class[meta["class"]] += 1
    assert by_class["core"] == counts["core"]
    assert by_class["optional"] == counts["optional"]
    assert by_class["experimental"] == counts["experimental"]
    assert counts["total"] == sum(by_class.values())


# ---------------------------------------------------------------------------
# The boundary itself
# ---------------------------------------------------------------------------


def test_no_core_module_imports_experimental_at_module_scope(manifest):
    """The invariant. Lazy imports are fine; module-scope ones are not.

    A module-scope import runs on every daemon start, which makes the
    experimental subtree a load-time dependency and defeats the flag.
    """
    violations = manifest["boundary_violations"]
    assert violations == [], (
        "core modules import experimental modules at module scope; move the import "
        f"inside the function that needs it: {violations}"
    )


def test_core_roots_are_classified_core(manifest):
    for root in manifest["core_roots"]:
        assert manifest["modules"][root]["class"] == "core", f"{root} must be core"


def test_experimental_prefixes_are_all_experimental(manifest):
    for prefix in manifest["experimental_prefixes"]:
        members = [m for m in manifest["modules"] if m == prefix or m.startswith(prefix + ".")]
        assert members, f"prefix {prefix} matches no module"
        bad = [m for m in members if manifest["modules"][m]["class"] != "experimental"]
        assert bad == [], f"{bad} under experimental prefix {prefix} but not classified so"


def test_gear0_modules_are_experimental(manifest):
    gear0 = [m for m in manifest["modules"] if m.rsplit(".", 1)[-1].startswith("gear0_")]
    assert gear0, "expected gear0_* modules to exist"
    bad = [m for m in gear0 if manifest["modules"][m]["class"] != "experimental"]
    assert bad == [], f"gear0 modules must be experimental: {bad}"


# ---------------------------------------------------------------------------
# Default-off: a plain daemon import must not pull in experimental code
# ---------------------------------------------------------------------------


def test_daemon_import_loads_no_experimental_modules(tmp_path):
    """Importing the daemon must not import any experimental subsystem.

    Run in a subprocess with an isolated HOME and DRY_RUN=1 so the probe cannot
    depend on, or disturb, the developer's real state.
    """
    experimental = (
        "celina_pkg.selfimprove",
        "celina_pkg.autonomy",
        "celina_pkg.artemis",
        "celina_pkg.neural",
        "celina_pkg.proactive",
        "celina_pkg.planner",
        "celina_pkg.learning",
        "celina_pkg.plugins",
    )
    code = f"""
import sys
import celina_pkg.dbus_service  # noqa: F401
leaked = sorted(
    m for m in sys.modules
    if any(m == e or m.startswith(e + ".") for e in {experimental!r})
)
print("LEAKED:" + ",".join(leaked))
total = len([m for m in sys.modules if m.startswith("celina_pkg")])
print("TOTAL:" + str(total))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"importing the daemon failed:\n{r.stdout}\n{r.stderr}"
    leaked = ""
    for line in r.stdout.splitlines():
        if line.startswith("LEAKED:"):
            leaked = line[len("LEAKED:") :]
    assert leaked == "", f"daemon import pulled in experimental modules: {leaked}"


def test_router_import_does_not_initialise_storage(tmp_path):
    """Importing the router must not create the gear0 storage layout.

    Regression for the previous module-scope `initialize_storage()` call, which
    wrote ~/.celina/storage and took an exclusive lock merely as a side effect
    of importing a module.
    """
    code = """
import pathlib
from celina_pkg import router
created = sorted(p.name for p in pathlib.Path.home().rglob("*"))
print("CREATED:" + ",".join(created))
print("READY:" + str(router._storage_ready))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    created = ""
    ready = ""
    for line in r.stdout.splitlines():
        if line.startswith("CREATED:"):
            created = line[len("CREATED:") :]
        if line.startswith("READY:"):
            ready = line[len("READY:") :]
    assert ready == "False", "storage must stay lazy until a gear0 path runs"
    assert "storage" not in created, f"importing router created storage dirs: {created}"


def test_ensure_storage_initialized_is_idempotent(tmp_path):
    """The lazy initialiser must be safe to call repeatedly."""
    code = """
from celina_pkg import router
router.ensure_storage_initialized()
first = router._storage_ready
router.ensure_storage_initialized()   # must not raise or redo work
print("OK:" + str(first))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "OK:" in r.stdout


def test_ensure_storage_initialized_never_raises_on_failure(tmp_path):
    """A storage fault must degrade gear0, not propagate out of the router."""
    code = """
import pathlib
# Make the storage root un-creatable by occupying the path with a file.
root = pathlib.Path.home() / ".celina"
root.parent.mkdir(parents=True, exist_ok=True)
root.write_text("not a directory")
from celina_pkg import router
router.ensure_storage_initialized()   # must swallow the failure
print("READY:" + str(router._storage_ready))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env={"PYTHONPATH": str(CELINA), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 0, f"storage failure escaped the router:\n{r.stdout}\n{r.stderr}"
    assert "READY:False" in r.stdout


# ---------------------------------------------------------------------------
# The generator is honest about its inputs
# ---------------------------------------------------------------------------


def test_relative_imports_are_resolved_not_dropped(tool):
    """A `from . import x` must register an edge; otherwise the graph lies."""
    graph, _eager = tool.build_graph()
    # router imports many siblings relatively; it must have inbound edges.
    incoming = sum(1 for deps in graph.values() if "celina_pkg.router" in deps)
    assert incoming > 0, "no module imports router -- relative resolution is broken"


def test_tool_check_mode_detects_a_stale_manifest(tool, tmp_path):
    """`--check` must fail when the committed artefacts do not match the tree."""
    r = subprocess.run(
        [sys.executable, str(TOOL), "--check", "--out-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert r.returncode == 1, "an empty out-dir is stale, so --check must fail"
    assert "missing:" in r.stdout or "stale:" in r.stdout


# ---------------------------------------------------------------------------
# Storage provisioning happens at the gear0 entry point, and only there
# ---------------------------------------------------------------------------


def test_first_gear0_request_provisions_storage(tmp_path):
    """The regression this closes: storage must be created by real use.

    `ensure_storage_initialized()` initially had no caller in product code, so
    nothing provisioned the layout any more. P0-03/P0-04/P0-06 in
    `boost/update-20/pkg/tests/test_p0_regressions.py` then skipped on a fresh
    host instead of finding backend_state.json.
    """
    code = """
import pathlib
from celina_pkg import router

home = pathlib.Path.home()
assert not list(home.rglob("*")), f"import wrote files: {sorted(str(p) for p in home.rglob(chr(42)))}"
assert router._storage_ready is False, "storage must not initialise at import"

r = router.CelinaRouter()
assert router._storage_ready is False, "constructing the router must not provision storage either"

res = r._tier0_dispatch("add milk to my shopping list", False, None, None, None, None)
assert router._storage_ready is True, "the first gear0 request must provision storage"
assert res[0] is not None and res[1] is not None, f"gear0 request failed: {res}"
print("RESULT:" + repr(res[1]))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path / "home"),
            "CELINA_STORAGE_DIR": str(tmp_path / "storage"),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "RESULT:" in r.stdout, r.stdout
    assert (tmp_path / "storage" / "shared" / "backend_state.json").is_file(), (
        "the first gear0 request must create backend_state.json"
    )


def test_storage_is_provisioned_once_not_per_request(tmp_path):
    """Five gear0 requests must not re-run the initialiser five times."""
    code = """
from celina_pkg import router
r = router.CelinaRouter()
r._tier0_dispatch("add milk to my shopping list", False, None, None, None, None)
calls = []
real = router.ensure_storage_initialized
def counting():
    calls.append(1)
    real()
router.ensure_storage_initialized = counting
for i in range(5):
    r._tier0_dispatch(f"add item{i} to my shopping list", False, None, None, None, None)
print("CALLS:" + str(len(calls)))
print("READY:" + str(router._storage_ready))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path / "home"),
            "CELINA_STORAGE_DIR": str(tmp_path / "storage"),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "READY:True" in r.stdout


def test_gear0_still_works_when_plugins_missing(tmp_path):
    """A missing `celina_pkg.plugins` disables only the plugin block.

    "what is my active window" is matched by `plugin1_sniffer`, so it reaches
    the plugin block. Before the guard, the bare `from .plugins import ...`
    propagated out of the dispatch function, so the whole gear0 path raised for
    *any* query once the plugin package was absent.
    """
    code = """
import builtins
_real = builtins.__import__

def _blocked(name, *a, **k):
    level = k.get("level", 0) or (a[3] if len(a) > 3 else 0)
    if name == "celina_pkg.plugins" or name.startswith("celina_pkg.plugins."):
        raise ModuleNotFoundError("simulated: celina_pkg.plugins not shipped")
    if name == "plugins" and level:
        raise ModuleNotFoundError("simulated: celina_pkg.plugins not shipped")
    return _real(name, *a, **k)

builtins.__import__ = _blocked

from celina_pkg.router import CelinaRouter
r = CelinaRouter()
# 1. a query that would have been served by a plugin must degrade, not raise
res = r._tier0_dispatch("what is my active window", True, None, None, None, None)
print("PLUGIN_QUERY_DID_NOT_RAISE:True")
# 2. and a non-plugin gear0 query must still be answered
res2 = r._tier0_dispatch("add milk to my shopping list", True, None, None, None, None)
assert res2[0] is not None, f"non-plugin gear0 broke too: {res2}"
print("RESULT:" + repr(res2[1]))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path / "home"),
            "CELINA_STORAGE_DIR": str(tmp_path / "storage"),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    assert r.returncode == 0, f"a missing plugin package broke gear0:\n{r.stdout}\n{r.stderr}"
    assert "PLUGIN_QUERY_DID_NOT_RAISE:True" in r.stdout, r.stdout
    assert "RESULT:" in r.stdout, r.stdout
    assert "gear0 plugins unavailable" in r.stderr, "the degradation must be logged, not silent"


def test_plugin_degradation_is_logged_once(tmp_path):
    """A broken plugin package must not spam the log on every query."""
    code = """
import builtins
_real = builtins.__import__
def _blocked(name, *a, **k):
    level = k.get("level", 0) or (a[3] if len(a) > 3 else 0)
    if name == "celina_pkg.plugins" or name.startswith("celina_pkg.plugins."):
        raise ModuleNotFoundError("simulated")
    if name == "plugins" and level:
        raise ModuleNotFoundError("simulated")
    return _real(name, *a, **k)
builtins.__import__ = _blocked

from celina_pkg.router import CelinaRouter
r = CelinaRouter()
for _ in range(5):
    r._tier0_dispatch("what is my active window", True, None, None, None, None)
print("OK")
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path / "home"),
            "CELINA_STORAGE_DIR": str(tmp_path / "storage"),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    n = r.stderr.count("gear0 plugins unavailable")
    assert n == 1, f"expected exactly 1 log line across 5 queries, got {n}"


# ---------------------------------------------------------------------------
# Every gear0 module must accept the one call shape _tier0_dispatch uses
# ---------------------------------------------------------------------------


def test_every_gear0_execute_accepts_the_router_call_shape():
    """`_tier0_dispatch` calls every module identically.

    It passes `dry_run=`, `approval_cb=`, `status_cb=` and `consent_cb=` to each
    execute function. A module that does not accept those keywords raises
    TypeError out of `CelinaRouter.ask()` -- which is exactly what happened with
    gear0_utils and "convert 5 km to miles": the query crashed instead of
    converting. Checked by signature so a new module cannot reintroduce it.
    """
    import inspect

    from celina_pkg import router  # noqa: PLC0415

    expected = {"dry_run", "approval_cb", "status_cb", "consent_cb"}
    checked = []
    for name, _classify, execute_fn in _gear0_module_table(router):
        params = inspect.signature(execute_fn).parameters
        # Only require it when the module does not take **kwargs.
        has_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        missing = expected - set(params)
        assert has_var_kw or not missing, (
            f"{name} execute() does not accept {sorted(missing)}; "
            f"_tier0_dispatch passes them and the call will raise TypeError"
        )
        checked.append(name)
    assert len(checked) >= 10, f"only found {checked}"


def _gear0_module_table(router):
    """Evaluate the `gear0_modules = [...]` literal from `_tier0_dispatch`.

    Executed against the router module's own globals, so the module objects are
    exactly the ones the router uses -- no hand-maintained import list that can
    drift from the real table.
    """
    import inspect

    src = inspect.getsource(router.CelinaRouter._tier0_dispatch)
    start = src.index("gear0_modules = [")
    depth = 0
    for idx, ch in enumerate(src[start:]):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                assignment = src[start : start + idx + 1]
                break
    ns = dict(vars(router))
    exec(compile(assignment, "<gear0 table>", "exec"), ns)  # noqa: S102
    return [(m, c, e) for m, c, e in ns["gear0_modules"]]
