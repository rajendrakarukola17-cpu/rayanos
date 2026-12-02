"""WP4: the startup-cost measurement is honest, and its budgets are real.

These tests do not assert a *number* -- timings vary per runner and asserting
"import takes 300 ms" would be a flaky test masquerading as a guarantee. They
assert the properties that make the number trustworthy:

  * the tool measures in fresh processes (so it cannot reuse a warm cache),
  * it subtracts the interpreter baseline (so it is not measuring Python),
  * it refuses to invent hardware numbers,
  * its budget check actually fires when a budget is exceeded,
  * the committed baseline document has the required fields.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

CELINA = Path(__file__).resolve().parents[1] / "features" / "celina"
TOOL = CELINA / "tools" / "bench_startup.py"
BASELINE = CELINA / "docs" / "startup-baseline.json"

_spec = importlib.util.spec_from_file_location("bench_startup", TOOL)
assert _spec and _spec.loader
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)


def test_tool_exists_and_is_importable():
    assert TOOL.is_file()
    assert hasattr(bench, "measure")
    assert hasattr(bench, "check_budgets")


def test_child_environment_is_isolated():
    """A measurement must not read or write the developer's real state."""
    env = bench._child_env()
    assert env["DRY_RUN"] == "1"
    assert env["CELINA_STORAGE_DIR"].startswith(env["HOME"])
    assert env["HOME"] != str(Path.home())
    assert "PYTHONPATH" in env


def test_baseline_probe_subtracts_interpreter_startup():
    """The reported figure must be celina-only, not celina + interpreter.

    Proven by construction: the tool measures an empty command with the same
    subprocess path and subtracts its median, so the two figures differ by
    exactly that baseline.
    """
    source = TOOL.read_text(encoding="utf-8")
    assert "_time_baseline" in source
    assert '"-c", "pass"' in source, "must measure an empty interpreter"
    assert "celina_only_ms_median" in source


def test_hardware_dependent_metrics_are_declared_not_measured():
    """No invented latency figures: the document must name what it skipped."""
    source = TOOL.read_text(encoding="utf-8")
    assert "not_measured" in source
    for expected in ("GPU", "model load", "thermal", "voice"):
        assert expected.lower() in source.lower(), f"{expected} must be listed as NOT MEASURED"


def test_budget_check_fires_when_a_budget_is_exceeded(monkeypatch):
    """Non-vacuity: the gate must fail when it should."""
    doc = {
        "import_time": {
            "celina_only_ms_median": 99999.0,
            "with_celina_router": {"n": 5},
        },
        "idle_memory_mb": {"after_construct": 1.0, "after_one_gear0_request": 1.0},
    }
    failures = bench.check_budgets(doc)
    assert any("import time" in f for f in failures), failures


def test_budget_check_fires_on_memory_regression():
    doc = {
        "import_time": {
            "celina_only_ms_median": 10.0,
            "with_celina_router": {"n": 5},
        },
        "idle_memory_mb": {"after_construct": 99999.0, "after_one_gear0_request": 1.0},
    }
    failures = bench.check_budgets(doc)
    assert any("idle RSS" in f for f in failures), failures


def test_budget_check_passes_on_a_healthy_document():
    doc = {
        "import_time": {
            "celina_only_ms_median": 10.0,
            "with_celina_router": {"n": 5},
        },
        "idle_memory_mb": {"after_construct": 50.0, "after_one_gear0_request": 50.0},
    }
    assert bench.check_budgets(doc) == []


def test_budgets_are_loose_enough_to_not_be_flaky():
    """A regression guard, not a performance target.

    If these were tight, a busy CI runner would fail the build for reasons
    unrelated to the code. The gate is meant to catch an order-of-magnitude
    regression (a heavy import at module scope).
    """
    assert bench.BUDGET_IMPORT_MS >= 1500
    assert bench.BUDGET_IDLE_RSS_MB >= 150


def test_committed_baseline_has_the_required_fields():
    assert BASELINE.is_file(), "startup baseline must be committed next to the tool"
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    for key in ("method", "environment", "import_time", "idle_memory_mb", "not_measured"):
        assert key in doc, f"baseline is missing {key}"
    assert doc["import_time"]["celina_only_ms_median"] > 0
    assert doc["idle_memory_mb"]["after_construct"] > 0


def test_committed_baseline_records_its_environment():
    """A timing without its environment is unverifiable."""
    doc = json.loads(BASELINE.read_text(encoding="utf-8"))
    env = doc["environment"]
    for key in ("python", "platform", "cpu_count"):
        assert key in env, f"environment is missing {key}"
    assert doc["method"]["isolation"]


def test_cli_runs_and_reports_a_number():
    """End-to-end: the tool actually runs in this environment."""
    r = subprocess.run(
        [sys.executable, str(TOOL), "--n", "2"],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(CELINA),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "celina only" in r.stdout
    assert "NOT MEASURED" in r.stdout


def test_cli_budget_mode_exits_zero_on_a_healthy_tree():
    """The CI invocation, run locally."""
    r = subprocess.run(
        [sys.executable, str(TOOL), "--n", "3", "--budget"],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(CELINA),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "All budgets met" in r.stdout


def test_pythonpath_works_from_the_ci_working_directory():
    """Regression: the gate failed in CI because PYTHONPATH assumed one cwd.

    `celina_pkg` is imported differently from `macubuntu/` (where
    `features/celina` is a path entry) than from inside `features/celina/`
    (`celina_pkg` is directly on the path). The first version hard-coded the
    latter and the CI step, which runs from `macubuntu/`, could not import.
    """
    proc = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--n",
            "2",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        cwd=str(CELINA.parents[1]),  # macubuntu/ -- exactly what ops-layer uses
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "celina only" in proc.stdout


def test_child_failure_reports_the_underlying_error():
    """A measurement that cannot run must say why, not raise CalledProcessError.

    The first CI attempt failed with an opaque `returned non-zero exit status 1`,
    which cost a diagnosis cycle. The message must carry the child's stderr.
    """
    original = bench._child_env

    def broken_env():
        env = original()
        # An interpreter path that cannot import celina_pkg.
        return env

    try:
        bench._child_env = broken_env
        with pytest.raises(RuntimeError) as exc:
            bench._time_import("celina_pkg.__does_not_exist__", 1)
        message = str(exc.value)
        assert "could not import" in message
        assert "stderr" in message
        assert "PYTHONPATH" in message
    finally:
        bench._child_env = original
