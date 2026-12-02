"""Regression tests for the optional-dependency import contract.

Two separate guarantees are covered here, and they are worth keeping apart:

1. **The gate works** -- `tools/check_optional_imports.py` must actually flag
   unguarded module-scope imports of optional deps (and must *not* flag the
   lazy / guarded forms). A checker that silently passes everything is worse
   than no checker, so these tests are written to fail if the detector is
   neutered.

2. **The package honours it** -- importing `celina_pkg.island_ui` must work
   with no PyGObject installed, and the GTK-free socket-IPC path must still
   function. This is the actual regression: before the fix, `import gi` sat
   unguarded at module scope, so `celina-island --toggle|--quit|--ask` died
   with ModuleNotFoundError on any machine without GTK.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]  # .../macubuntu (file lives in macubuntu/tests/)
CELINA = REPO_ROOT / "features" / "celina"
TOOL = CELINA / "tools" / "check_optional_imports.py"

sys.path.insert(0, str(CELINA))

# `tools/` is not a package, so load the checker by path rather than by module
# name -- this keeps the test independent of how pytest sets sys.path.
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("check_optional_imports", TOOL)
assert _spec and _spec.loader, f"cannot load checker at {TOOL}"
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


# ---------------------------------------------------------------------------
# 1. The detector
# ---------------------------------------------------------------------------


def _violations_for(tmp_path: Path, source: str) -> list[dict[str, object]]:
    (tmp_path / "mod.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return gate.audit_module(tmp_path / "mod.py", root=tmp_path)


def test_gate_flags_unguarded_module_scope_optional_import(tmp_path):
    """`import gi` at module scope is exactly the bug that broke celina-island."""
    v = _violations_for(tmp_path, "import gi\n")
    assert len(v) == 1
    assert v[0]["dep"] == "gi"
    assert v[0]["line"] == 1


def test_gate_flags_from_import_of_optional_dep(tmp_path):
    v = _violations_for(tmp_path, "from gi.repository import Gtk\n")
    assert len(v) == 1
    assert v[0]["dep"] == "gi"


def test_gate_accepts_lazy_import_inside_function(tmp_path):
    v = _violations_for(
        tmp_path,
        """
        def draw():
            import gi
            return gi
        """,
    )
    assert v == []


def test_gate_accepts_try_except_importerror(tmp_path):
    v = _violations_for(
        tmp_path,
        """
        try:
            import gi
        except ImportError:
            gi = None
        """,
    )
    assert v == []


def test_gate_accepts_try_except_module_not_found(tmp_path):
    v = _violations_for(
        tmp_path,
        """
        try:
            import torch
        except ModuleNotFoundError:
            torch = None
        """,
    )
    assert v == []


def test_gate_rejects_bare_except_as_a_guard(tmp_path):
    """A bare `except:` hides the diagnostic, so it is not accepted as a guard."""
    v = _violations_for(
        tmp_path,
        """
        try:
            import gi
        except:
            gi = None
        """,
    )
    assert len(v) == 1, "bare except must not count as a real ImportError guard"


def test_gate_ignores_core_pinned_deps(tmp_path):
    """`requests` is pinned in requirements.txt, so it is not an optional dep."""
    (tmp_path / "mod.py").write_text("import requests\n", encoding="utf-8")
    assert gate.audit_module(tmp_path / "mod.py", root=tmp_path) == []


def test_gate_reports_relative_paths_under_custom_root(tmp_path):
    (tmp_path / "mod.py").write_text("import gi\n", encoding="utf-8")
    v = gate.audit_module(tmp_path / "mod.py", root=tmp_path)
    assert v[0]["file"] == "mod.py", "labels must be relative to the scanned root"


def test_gate_cli_exits_nonzero_on_violation(tmp_path):
    (tmp_path / "bad.py").write_text("import gi\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(TOOL), "--pkg", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL" in r.stdout


def test_gate_cli_exits_zero_when_clean(tmp_path):
    (tmp_path / "good.py").write_text("def f():\n    import gi\n    return gi\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(TOOL), "--pkg", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_real_package_is_clean():
    """The shipped tree must pass its own gate."""
    violations = gate.scan()
    assert violations == [], f"unguarded optional imports: {violations}"


# ---------------------------------------------------------------------------
# 2. The package honours it
# ---------------------------------------------------------------------------


def test_island_ui_imports_without_gtk():
    """celina_pkg.island_ui must be importable on a box with no PyGObject.

    Run in a subprocess with `gi` blocked so the result cannot depend on
    whether the *test* environment happens to have GTK installed.
    """
    code = textwrap.dedent(
        """
        import sys, builtins
        _real_import = builtins.__import__
        def _blocked(name, *a, **k):
            if name == "gi" or name.startswith("gi."):
                raise ModuleNotFoundError("No module named 'gi'")
            return _real_import(name, *a, **k)
        builtins.__import__ = _blocked
        sys.modules.pop("gi", None)

        from celina_pkg import island_ui as i
        assert i.GTK_AVAILABLE is False, "GTK should have been reported unavailable"
        assert i.GTK_IMPORT_ERROR is not None
        print("OK")
        """
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={"PYTHONPATH": str(CELINA), "PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 0, f"importing island_ui without gi failed:\n{r.stdout}\n{r.stderr}"
    assert "OK" in r.stdout


def test_island_ui_ui_path_fails_cleanly_without_gtk(tmp_path):
    """With no daemon and no GTK, the UI path must exit 1 with a real message."""
    code = textwrap.dedent(
        """
        import sys, builtins
        _real_import = builtins.__import__
        def _blocked(name, *a, **k):
            if name == "gi" or name.startswith("gi."):
                raise ModuleNotFoundError("No module named 'gi'")
            return _real_import(name, *a, **k)
        builtins.__import__ = _blocked
        sys.modules.pop("gi", None)
        import runpy, sys as _s
        _s.argv = ["celina-island", "--toggle"]
        runpy.run_module("celina_pkg.island_ui", run_name="__main__")
        """
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={"PYTHONPATH": str(CELINA), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 1, f"expected clean exit 1, got {r.returncode}:\n{r.stderr}"
    assert "GTK" in r.stderr
    assert "python3-gi" in r.stderr, "the error must say how to fix it"
    assert "Traceback" not in r.stderr, "a missing optional dep must not print a traceback"


def test_island_ui_socket_ipc_works_without_gtk(tmp_path):
    """The whole point: `--toggle` must reach the daemon with no GTK installed."""
    code = textwrap.dedent(
        """
        import builtins, os, socket, subprocess, sys, threading

        _real_import = builtins.__import__
        def _blocked(name, *a, **k):
            if name == "gi" or name.startswith("gi."):
                raise ModuleNotFoundError("No module named 'gi'")
            return _real_import(name, *a, **k)
        builtins.__import__ = _blocked
        sys.modules.pop("gi", None)

        from celina_pkg import island_ui as i
        path = i.SOCKET_PATH
        if os.path.exists(path):
            os.unlink(path)
        got = []

        def serve():
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.bind(path)
            s.listen(1)
            c, _ = s.accept()
            got.append(c.recv(64).decode())
            c.close()
            s.close()

        t = threading.Thread(target=serve)
        t.start()
        r = subprocess.run(
            [sys.executable, "-m", "celina_pkg.island_ui", "--toggle"],
            capture_output=True, text=True, timeout=60,
            env={**os.environ, "PYTHONPATH": os.getcwd()},
        )
        t.join(timeout=30)
        try:
            os.unlink(path)
        except OSError:
            pass
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert got == ["toggle"], got
        print("OK")
        """
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=240,
        cwd=str(CELINA),
        env={"PYTHONPATH": str(CELINA), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "OK" in r.stdout


def test_island_ui_exposes_gtk_availability_flag():
    """The module must publish both the flag and the reason, for doctor/diagnostics.

    They are assigned inside the try/except (one branch each), so look at the
    whole tree rather than only top-level statements.
    """
    src = (CELINA / "celina_pkg" / "island_ui.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    assigned = {
        t.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name)
    }
    assert "GTK_AVAILABLE" in assigned
    assert "GTK_IMPORT_ERROR" in assigned


def test_island_ui_has_no_unguarded_gtk_import_left():
    """Pin the exact regression: no bare `import gi` anywhere at module scope."""
    src = (CELINA / "celina_pkg" / "island_ui.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    top_level_imports = [
        node
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        and any((a.name.split(".")[0] == "gi") for a in getattr(node, "names", []))
        or (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and (node.module or "").split(".")[0] == "gi"
        )
    ]
    assert top_level_imports == [], (
        "island_ui must not import gi at module scope; wrap it in try/except ImportError"
    )
