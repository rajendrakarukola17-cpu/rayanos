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
