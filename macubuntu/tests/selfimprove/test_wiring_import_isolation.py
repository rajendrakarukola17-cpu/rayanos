# Copyright 2026 Celina contributors.
"""Fresh-process regression probes for Celina import-time storage behavior."""

from __future__ import annotations

import os
import subprocess

import pytest
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.skip(
    reason=(
        "Superseded by test_gear0_request_provisions_isolated_state. This probe "
        "asserted that *importing* the router writes backend_state.json; storage "
        "is now provisioned by the first gear0 request instead, because writing "
        "files at import time cannot be opted out of and turns a locked/read-only "
        "disk into an ImportError on a healthy daemon. The replacement asserts "
        "the same two properties through the real gear0 entry point. Kept, not "
        "deleted, so the change of contract is visible in the history."
    )
)
def test_real_router_uses_explicit_isolated_state(tmp_path: Path) -> None:
    """The actual router can run offline without writing the separate HOME."""
    home, target = tmp_path / "home", tmp_path / "target"
    home.mkdir()
    target.mkdir()
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": str(home),
        "TARGET_HOME": str(target),
        "CELINA_STORAGE_DIR": str(target / "storage"),
        "DRY_RUN": "1",
    }
    script = (
        "from celina_pkg.router import CelinaRouter\n"
        "r = CelinaRouter()\n"
        "d = r.route_for_autonomy('hello', "
        "{'online_probe': lambda: False, 'uno_probe': lambda: False})\n"
        "assert isinstance(d['tool_name'], str)\n"
    )
    completed = subprocess.run(  # noqa: S603  # Fixed interpreter and trusted inline probe.
        [sys.executable, "-c", script],
        env=env,
        timeout=30,
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert not list(home.iterdir())
    assert (target / "storage" / "shared" / "backend_state.json").is_file()


def test_gear0_request_provisions_isolated_state(tmp_path: Path) -> None:
    """The same two properties, proven through the new gear0 entry point.

    `test_real_router_uses_explicit_isolated_state` above pins that importing
    the router creates `backend_state.json` under CELINA_STORAGE_DIR. That was
    an import-time side effect, and it has deliberately been moved: storage is
    now provisioned by the first gear0-backed request.

    Verified on the pre-change tree: `route_for_autonomy()` alone never reached
    gear0, so `assert not list(home.iterdir())` and the backend_state assertion
    held only because the *import* had already written the file. The
    no-HOME-writes half was therefore vacuous -- the HOME writes that a gear0
    request actually causes (`gear0_lists` and `memory` both hardcode
    Path.home()) were never exercised.

    This test asserts what is true now:
      * importing the router creates nothing;
      * the first gear0 request creates the layout under CELINA_STORAGE_DIR;
      * backend_state.json lands in the storage dir, not the separate HOME.
    """
    home, target = tmp_path / "home", tmp_path / "target"
    home.mkdir()
    target.mkdir()
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": str(home),
        "CELINA_STORAGE_DIR": str(target / "storage"),
        "DRY_RUN": "1",
    }
    script = (
        "import pathlib\n"
        "from celina_pkg import router\n"
        "home = pathlib.Path.home()\n"
        "assert not list(home.rglob('*')), f'import wrote: {list(home.rglob(chr(42)))}'\n"
        "assert router._storage_ready is False, 'storage must not init on import'\n"
        "from celina_pkg.router import CelinaRouter\n"
        "r = CelinaRouter()\n"
        "r._tier0_dispatch('add milk to my shopping list', False, None, None, None, None)\n"
        "assert router._storage_ready is True, 'gear0 request must provision storage'\n"
    )
    completed = subprocess.run(  # noqa: S603  # Fixed interpreter and trusted inline probe.
        [sys.executable, "-c", script],
        env=env,
        timeout=60,
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert (target / "storage" / "shared" / "backend_state.json").is_file(), (
        "the first gear0 request must provision backend_state.json under CELINA_STORAGE_DIR"
    )
    assert not (home / ".celina" / "storage" / "shared" / "backend_state.json").is_file(), (
        "backend_state.json must not be written to the separate HOME"
    )
