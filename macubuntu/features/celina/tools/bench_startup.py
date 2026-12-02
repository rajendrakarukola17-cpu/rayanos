#!/usr/bin/env python3
"""Startup cost of the Celina runtime: import time and idle RSS.

What this measures, and only this
---------------------------------
Two numbers decide whether the daemon is usable on a small machine, and neither
needs hardware:

  * **import time** -- how long `import celina_pkg.router` takes, i.e. what the
    user waits for before the first prompt is even accepted.
  * **idle RSS** -- resident memory after construction and after one gear0
    request, i.e. what the process costs while sitting there.

Both are measured in fresh child processes so no previous measurement, import
cache warming, or interpreter state contaminates the next.

What this deliberately does NOT measure
---------------------------------------
Anything requiring specific hardware: GPU/NPU latency, disk throughput, thermal
behaviour, wake-from-suspend, model inference speed. Those are reported as
**NOT MEASURED** rather than estimated, because a number from a CI runner's
shared vCPU is not a number about the user's laptop and would be misleading in
a way that looks authoritative.

Method (reported with every number)
-----------------------------------
  * import time: median of N fresh interpreters, each a `python -c` that
    imports the module and exits. Subprocess overhead is measured the same way
    with an empty `-c` and subtracted, so the figure is the import itself.
  * idle RSS: `/proc/self/statm` of one child that imports, constructs
    `CelinaRouter`, optionally issues one gear0 request, and reports. Baseline
    RSS of a bare interpreter is subtracted so the figure is Celina's cost.
  * Environment is recorded (Python version, platform, CPU count) because a
    timing without its environment is unverifiable.

Usage
-----
    python3 tools/bench_startup.py                 # measure, human output
    python3 tools/bench_startup.py --json out.json # machine-readable
    python3 tools/bench_startup.py --budget        # fail on regression
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_N = 7

#: Budgets. These are *guards against regressions on this class of runner*, not
#: promises about user hardware, and they are deliberately loose: the point is to
#: catch a 3x regression (an accidental heavy import at module scope), not to
#: police a 5% drift that would make the gate flaky.
BUDGET_IMPORT_MS = 2500.0
BUDGET_IDLE_RSS_MB = 220.0
BUDGET_RSS_AFTER_REQUEST_MB = 260.0


def _child_env() -> dict[str, str]:
    """Environment for a measurement child.

    PYTHONPATH is built from the *caller's* working directory, not from this
    file's location, because `celina_pkg` is imported as a package from
    `macubuntu/` (where `features/celina` is a path entry) as well as from inside
    `features/celina/` (`celina_pkg` directly). Hard-coding one of those broke the
    CI invocation, which runs from `macubuntu/`. Any existing PYTHONPATH entries
    are preserved so other path setups keep working.
    """
    env = dict(os.environ)
    roots = [str(CELINA_ROOT), str(Path.cwd()), str(Path.cwd() / "features" / "celina")]
    existing = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    seen: list[str] = []
    for entry in [*existing, *roots]:
        resolved = str(Path(entry).resolve()) if entry else entry
        if resolved and resolved not in seen and Path(entry).exists():
            seen.append(resolved)
    env["PYTHONPATH"] = os.pathsep.join(seen)
    # Isolate HOME so a real ~/.celina cannot change the measurement.
    env["HOME"] = tempfile.mkdtemp(prefix="bench_home_")
    env["CELINA_STORAGE_DIR"] = str(Path(env["HOME"]) / ".celina" / "storage")
    env["DRY_RUN"] = "1"
    # Keep the measurement about our code, not about a stale pycache.
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _time_import(module: str, n: int) -> list[float]:
    """Wall-clock ms for a fresh interpreter to import `module` and exit."""
    env = _child_env()
    probe = f"import {module}"
    times = []
    for i in range(n):
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-c", probe], env=env, capture_output=True, text=True, timeout=300
        )
        if proc.returncode != 0:
            # A bare CalledProcessError says nothing about why the measurement
            # could not run, which is exactly what happened the first time this
            # ran in CI. Report the child's error and the environment it used.
            raise RuntimeError(
                f"could not import {module!r} in the measurement child "
                f"(attempt {i + 1}/{n}):\n"
                f"  interpreter: {sys.executable}\n"
                f"  PYTHONPATH : {env.get('PYTHONPATH')}\n"
                f"  stderr     :\n{proc.stderr.strip()}"
            )
        times.append((time.perf_counter() - t0) * 1000.0)
    return times


def _time_baseline(n: int) -> list[float]:
    """Same measurement with an empty command: the interpreter's own cost."""
    env = _child_env()
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        subprocess.run(
            [sys.executable, "-c", "pass"], env=env, capture_output=True, timeout=300, check=True
        )
        times.append((time.perf_counter() - t0) * 1000.0)
    return times


_RSS_PROBE = """
import os, sys, json
sys.path.insert(0, {celina!r})
def rss_mb():
    with open("/proc/self/statm") as fh:
        pages = int(fh.read().split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
base = rss_mb()
import celina_pkg.router as R
after_import = rss_mb()
r = R.CelinaRouter()
after_construct = rss_mb()
try:
    r._tier0_dispatch({query!r}, False, None, None, None, None)
except TypeError:
    r._tier0_dispatch({query!r}, False, None, None, None)
after_request = rss_mb()
print(json.dumps({{
    "base": base, "after_import": after_import,
    "after_construct": after_construct, "after_request": after_request,
}}))
"""


def _rss_profile(query: str) -> dict[str, float]:
    env = _child_env()
    code = _RSS_PROBE.format(celina=str(CELINA_ROOT), query=query)
    out = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=300
    )
    if out.returncode != 0:
        raise RuntimeError(f"RSS probe failed:\n{out.stdout}\n{out.stderr}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def _summarise(label: str, samples: list[float]) -> dict[str, float]:
    return {
        "label": label,
        "n": len(samples),
        "median_ms": round(statistics.median(samples), 1),
        "min_ms": round(min(samples), 1),
        "max_ms": round(max(samples), 1),
        "stdev_ms": round(statistics.stdev(samples), 1) if len(samples) > 1 else 0.0,
    }


def measure(n: int = DEFAULT_N) -> dict[str, object]:
    """Run every measurement and return the result document."""
    baseline = _time_baseline(n)
    imports = _time_import("celina_pkg.router", n)

    base_med = statistics.median(baseline)
    net = [t - base_med for t in imports]

    rss = _rss_profile("add milk to my shopping list")

    result: dict[str, object] = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": {
            "import_time": (
                "median wall-clock of N fresh interpreters running `python -c "
                "'import celina_pkg.router'`, minus the same measurement with an "
                "empty command (interpreter startup)"
            ),
            "idle_rss": (
                "resident set of one child after import / construction / one gear0 "
                "request, read from /proc/self/statm, minus bare interpreter RSS"
            ),
            "isolation": "fresh HOME and CELINA_STORAGE_DIR per child, DRY_RUN=1",
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "runner": os.environ.get("RUNNER_NAME", "local"),
        },
        "import_time": {
            "baseline_interpreter": _summarise("bare interpreter", baseline),
            "with_celina_router": _summarise("import celina_pkg.router", imports),
            "celina_only_ms_median": round(statistics.median(net), 1),
        },
        "idle_memory_mb": {
            "bare_interpreter": round(rss["base"], 1),
            "after_import": round(rss["after_import"] - rss["base"], 1),
            "after_construct": round(rss["after_construct"] - rss["base"], 1),
            "after_one_gear0_request": round(rss["after_request"] - rss["base"], 1),
        },
        "not_measured": [
            "GPU / NPU inference latency (needs the target hardware)",
            "model load and first-token latency (needs weights, which are not bundled)",
            "disk throughput and NVMe mmap behaviour under memory pressure",
            "wake-from-suspend and thermal behaviour",
            "end-to-end voice round-trip (needs microphone and speaker)",
        ],
        "budgets": {
            "import_ms": BUDGET_IMPORT_MS,
            "idle_rss_mb": BUDGET_IDLE_RSS_MB,
            "rss_after_request_mb": BUDGET_RSS_AFTER_REQUEST_MB,
        },
    }
    return result


def check_budgets(doc: dict[str, object]) -> list[str]:
    """Return a list of budget violations (empty means pass)."""
    failures = []
    imp = doc["import_time"]  # type: ignore[index]
    rss = doc["idle_memory_mb"]  # type: ignore[index]

    net = imp["celina_only_ms_median"]
    if net > BUDGET_IMPORT_MS:
        failures.append(
            f"import time {net} ms exceeds budget {BUDGET_IMPORT_MS} ms "
            f"(median of {imp['with_celina_router']['n']} fresh interpreters)"
        )

    idle = rss["after_construct"]
    if idle > BUDGET_IDLE_RSS_MB:
        failures.append(f"idle RSS {idle} MB exceeds budget {BUDGET_IDLE_RSS_MB} MB")

    after = rss["after_one_gear0_request"]
    if after > BUDGET_RSS_AFTER_REQUEST_MB:
        failures.append(
            f"RSS after one gear0 request {after} MB exceeds budget "
            f"{BUDGET_RSS_AFTER_REQUEST_MB} MB"
        )
    return failures


def render(doc: dict[str, object]) -> str:
    imp = doc["import_time"]  # type: ignore[index]
    rss = doc["idle_memory_mb"]  # type: ignore[index]
    env = doc["environment"]  # type: ignore[index]
    b_imp = imp["baseline_interpreter"]
    w_imp = imp["with_celina_router"]
    lines = [
        "Celina startup cost",
        "=" * 62,
        f"measured     {doc['measured_at']}",
        f"environment  Python {env['python']}, {env['cpu_count']} CPU, {env['runner']}",
        "",
        "import time (median of n fresh interpreters, interpreter start subtracted)",
        f"  bare interpreter   {b_imp['median_ms']:>8.1f} ms  (n={b_imp['n']})",
        f"  import celina_pkg  {w_imp['median_ms']:>8.1f} ms  (n={w_imp['n']})",
        f"  celina only        {imp['celina_only_ms_median']:>8.1f} ms  "
        f"[budget {doc['budgets']['import_ms']}]",
        "",
        "idle resident memory (bare interpreter subtracted)",
        f"  after import       {rss['after_import']:>8.1f} MB",
        f"  after construct    {rss['after_construct']:>8.1f} MB  "
        f"[budget {doc['budgets']['idle_rss_mb']}]",
        f"  after 1 gear0 req  {rss['after_one_gear0_request']:>8.1f} MB  "
        f"[budget {doc['budgets']['rss_after_request_mb']}]",
        "",
        "NOT MEASURED (needs hardware; not estimated on purpose)",
    ]
    lines.extend(f"  - {item}" for item in doc["not_measured"])  # type: ignore[attr-defined]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=DEFAULT_N, help="samples per measurement")
    ap.add_argument("--json", type=Path, help="write the result document here")
    ap.add_argument("--budget", action="store_true", help="exit 1 on a budget violation")
    args = ap.parse_args(argv)

    doc = measure(args.n)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.json}")
        return 0

    print(render(doc))
    if args.budget:
        failures = check_budgets(doc)
        if failures:
            print("\nBUDGET FAILURES", file=sys.stderr)
            for f in failures:
                print(f"  - {f}", file=sys.stderr)
            return 1
        print("\nAll budgets met.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
