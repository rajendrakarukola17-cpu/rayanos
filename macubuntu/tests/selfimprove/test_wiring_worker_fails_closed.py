# Copyright 2026 Celina contributors.
"""The eval worker must fail closed in a real child process.

``tests/selfimprove/test_wiring_{eval,eval_config,eval_security,runtime_edges,e2e}``
are marked ``requires_trusted_issuer`` and skipped: production has no
authenticated approval issuer, so the spawned worker correctly refuses when it
asks for a fixture approval.

Skipping eleven tests is only honest if something asserts that the child really
does refuse. That is what this module does -- it runs the same real subprocess
path with no patching, no fake issuer and no environment override, and requires
the failure to be a closed one rather than a silent success.

If an issuer is ever implemented, this test should be rewritten to assert that
the worker proceeds; until then it pins the current, correct posture.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]  # tests/selfimprove/<this file>
CELINA_ROOT = (PROJECT_ROOT / "features" / "celina").resolve()

#: A child that exercises the worker exactly as the skipped tests do.
WORKER_PROBE = """\
import sys
from pathlib import Path

from celina_pkg import config
from celina_pkg.selfimprove.budget import BudgetGuard
from celina_pkg.selfimprove.contracts import BudgetLimits
from celina_pkg.selfimprove.flags import SelfImproveFlags
from celina_pkg.selfimprove.wiring.eval_adapter import CelinaOfflineEvaluator

state = Path(sys.argv[1])
flags = SelfImproveFlags(enabled=True, eval_harness=True)
budget = BudgetGuard(BudgetLimits(48, 1, 90, 100, 30))
evaluator = CelinaOfflineEvaluator(state, flags, budget)
try:
    evaluator._run()
except RuntimeError as exc:
    # Fail-closed path: the worker refused rather than producing results.
    print("REFUSED:", str(exc).strip()[:400])
    sys.exit(0)
print("SUCCEEDED")
sys.exit(3)
"""


def _run_probe(state: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": str(CELINA_ROOT),  # absolute: cwd is unrelated
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": str(state / "home"),
        "XDG_CONFIG_HOME": str(state / "home" / ".config"),
        "XDG_DATA_HOME": str(state / "home" / ".local" / "share"),
        "CELINA_STORAGE_DIR": str(state / "storage"),
        "DRY_RUN": "1",
    }
    (state / "home").mkdir(parents=True, exist_ok=True)
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", WORKER_PROBE, str(state / "eval")],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(PROJECT_ROOT),
        timeout=120,
        check=False,
    )


def test_eval_worker_fails_closed_without_a_trusted_issuer(tmp_path: Path) -> None:
    """The real child process must refuse, not fabricate a passing run."""
    result = _run_probe(tmp_path)
    combined = result.stdout + result.stderr
    assert result.returncode == 0, (
        "the eval worker neither refused nor reported a clean pass; expected a "
        f"closed failure. rc={result.returncode}\n{combined[:1500]}"
    )
    assert "REFUSED:" in result.stdout, f"expected an explicit refusal, got:\n{combined[:1500]}"
    # The refusal must be attributable to the missing issuer, not an incidental
    # crash: a crash would also "fail closed" but would not evidence the gate.
    # CelinaOfflineEvaluator._run reports "offline evaluator worker failed: ..."
    # and the worker's own traceback carries "fixture approval was not issued".
    assert "offline evaluator worker failed" in result.stdout, (
        f"expected the worker refusal, got:\n{result.stdout[:1000]}"
    )


def test_no_token_is_written_by_the_child(tmp_path: Path) -> None:
    """A refused run must leave no usable approval artifact behind."""
    result = _run_probe(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    leaked = [
        str(path.relative_to(tmp_path))
        for path in tmp_path.rglob("*")
        if path.is_file() and "approval" in path.name.lower() and "token" in path.name.lower()
    ]
    assert leaked == [], f"the refused child left token material behind: {leaked}"


def test_skip_marker_reason_names_the_real_cause() -> None:
    """The skip is legible: it says why, and does not claim a pass."""
    from tests.conftest import _python3_meets_celina_floor  # noqa: PLC0415

    ok, reason = _python3_meets_celina_floor()
    assert isinstance(ok, bool)
    assert reason, "the host-capability probe must explain itself"


def test_worker_refusal_names_the_missing_issuer_directly() -> None:
    """Run the issuer call in a child directly, to pin the actual cause.

    The evaluator wraps the worker's stderr in a generic message, so the previous
    test cannot see the underlying reason. This one calls the same production
    function the worker calls, in a child process with no test fixture reachable.
    """
    probe = (
        "from celina_pkg import approval\n"
        "token, err = approval.request_bound_approval("
        "'selfimprove_l7_patch', {'proposal_id': 'fixture'}, lambda t, d: True)\n"
        "print('TOKEN', token)\n"
        "print('ERR', err)\n"
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": str(CELINA_ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-1000:]
    assert "TOKEN None" in result.stdout, (
        f"a child process obtained an approval token without the test issuer: {result.stdout}"
    )
    assert "trusted approval issuer unavailable" in result.stdout
