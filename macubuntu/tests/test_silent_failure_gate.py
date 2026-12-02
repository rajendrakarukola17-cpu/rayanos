"""Tests for the silent-failure gate (F-26 class) and the offload fix it found.

Two things are covered:

1. **The detector works.** A checker that passes everything is worse than none,
   so the detector's positive and negative cases are both asserted -- including
   the deliberately-narrow claim that a ``pass`` handler in a function that can
   also return a failure value is *not* flagged.

2. **The defect it found is fixed.** `DynamicIsland._run_timely_offload`
   returned True unconditionally while its background worker swallowed every
   exception. A failed RAM reclaim was therefore indistinguishable from a
   successful one.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CELINA = REPO_ROOT / "features" / "celina"
TOOL = CELINA / "tools" / "check_silent_failures.py"

sys.path.insert(0, str(CELINA))

_spec = importlib.util.spec_from_file_location("check_silent_failures", TOOL)
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


def _findings(tmp_path: Path, source: str):
    (tmp_path / "mod.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return gate.examine(tmp_path / "mod.py")


# ---------------------------------------------------------------------------
# 1. The detector
# ---------------------------------------------------------------------------


def test_detects_swallowed_exception_reported_as_success(tmp_path):
    """The F-26 shape exactly: pass, then claim success, no failure path."""
    findings, allowed = _findings(
        tmp_path,
        """
        def do_work():
            try:
                risky()
            except Exception:
                pass
            return True
        """,
    )
    assert len(findings) == 1, findings
    assert findings[0]["function"] == "do_work"


def test_detects_swallowed_exception_in_main_returning_zero(tmp_path):
    """A daemon that exits 0 after swallowing a fatal error looks healthy."""
    findings, _ = _findings(
        tmp_path,
        """
        def main():
            try:
                start()
            except Exception:
                pass
            return 0
        """,
    )
    assert len(findings) == 1


def test_allows_swallow_when_a_failure_path_exists(tmp_path):
    """If the caller can observe failure, swallowing is not this bug class."""
    findings, _ = _findings(
        tmp_path,
        """
        def do_work():
            try:
                risky()
                return True
            except Exception:
                pass
            return False
        """,
    )
    assert findings == [], findings


def test_allows_swallow_when_function_never_claims_success(tmp_path):
    """A purely side-effecting function returning None is fine."""
    findings, _ = _findings(
        tmp_path,
        """
        def log_something():
            try:
                risky()
            except Exception:
                pass
        """,
    )
    assert findings == []


def test_allows_logged_exception(tmp_path):
    """Logging instead of `pass` removes the ambiguity, so it is not flagged."""
    findings, _ = _findings(
        tmp_path,
        """
        import logging
        log = logging.getLogger(__name__)

        def do_work():
            try:
                risky()
            except Exception as exc:
                log.warning("failed: %s", exc)
            return True
        """,
    )
    assert findings == [], findings


def test_reviewed_allowlist_suppresses_with_a_reason():
    """Every allowlist entry must carry a written reason."""
    for key, reason in gate.REVIEWED_OK.items():
        assert isinstance(reason, str) and len(reason) > 20, f"{key} has no real reason"
        assert ":" in key, f"{key} is not a file:function key"


def test_cli_strict_fails_on_a_finding(tmp_path):
    (tmp_path / "bad.py").write_text(
        textwrap.dedent(
            """
            def do_work():
                try:
                    risky()
                except Exception:
                    pass
                return True
            """
        ),
        encoding="utf-8",
    )
    r = subprocess.run(
        [sys.executable, str(TOOL), "--pkg", str(tmp_path), "--strict"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL" in r.stdout


def test_real_package_has_no_unexplained_silent_failures():
    findings, _allowed = gate.scan()
    assert findings == [], f"unexplained silent failures: {findings}"


# ---------------------------------------------------------------------------
# 2. The defect the gate found
# ---------------------------------------------------------------------------


def test_timely_offload_records_success(tmp_path):
    """A successful reclaim must record True."""
    code = """
import sys, time
from unittest.mock import MagicMock
import celina_pkg.island_ui as iui

# Construct DynamicIsland without a real GTK window.
win = iui.DynamicIsland.__new__(iui.DynamicIsland)
win._router = None
win._busy = False
win._edge_glow = None
win._check_proactive_world_triggers = lambda: None
iui._release_os_memory = lambda: None
win.last_offload_ok = None
win.last_offload_error = None

assert win._run_timely_offload() is True, "start signal must still be True"
for _ in range(100):
    if win.last_offload_ok is not None:
        break
    time.sleep(0.01)
print("OK:" + str(win.last_offload_ok))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "OK:True" in r.stdout, r.stdout


def test_timely_offload_records_failure(tmp_path):
    """A raising worker must record False and the reason, not silently succeed."""
    code = """
import sys, time
import celina_pkg.island_ui as iui

win = iui.DynamicIsland.__new__(iui.DynamicIsland)
win._router = None
win._busy = False
win._edge_glow = None
win.last_offload_ok = None
win.last_offload_error = None

def boom():
    raise RuntimeError("reclaim exploded")

win._check_proactive_world_triggers = boom
iui._release_os_memory = lambda: None

assert win._run_timely_offload() is True
for _ in range(100):
    if win.last_offload_ok is not None:
        break
    time.sleep(0.01)
print("OK:" + str(win.last_offload_ok))
print("ERR:" + str(win.last_offload_error))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env={
            "PYTHONPATH": str(CELINA),
            "HOME": str(tmp_path),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "OK:False" in r.stdout, "a failed reclaim must not report success"
    assert "reclaim exploded" in r.stdout, "the reason must be retained for diagnosis"


def test_timely_offload_never_propagates_into_the_main_loop(tmp_path):
    """The swallow must remain: a reclaim failure may not kill the UI thread."""
    code = """
import celina_pkg.island_ui as iui

win = iui.DynamicIsland.__new__(iui.DynamicIsland)
win._router = None
win._busy = False
win._edge_glow = None
win.last_offload_ok = None
win.last_offload_error = None

def boom():
    raise RuntimeError("boom")

win._check_proactive_world_triggers = boom
iui._release_os_memory = lambda: None
win._run_timely_offload()   # must not raise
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
            "HOME": str(tmp_path),
            "DRY_RUN": "1",
            "PATH": "/usr/bin:/bin",
        },
    )
    assert r.returncode == 0, f"offload failure escaped into the caller:\n{r.stderr}"
    assert "OK" in r.stdout
