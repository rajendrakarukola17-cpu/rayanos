# WP4 — startup cost, measured

Reproduce with:

```
python3 macubuntu/features/celina/tools/bench_startup.py --n 7   # from the repo root
python3 .../bench_startup.py --n 7 --json out.json               # machine-readable
python3 .../bench_startup.py --n 5 --budget                      # CI gate
```

The `project-tests` job runs the `--budget` form on every PR, so these numbers
are enforced rather than merely recorded.

**Why that job and not the static one:** the benchmark performs a real
`import celina_pkg.router`, and `ops-layer` installs no third-party packages by
design, so `import requests` fails there. The first version of this gate was in
`ops-layer` and failed CI for exactly that reason. The static-tier constraint is
the point of that job, so the gate moved rather than adding deps to it.

## Method

| What | How |
| --- | --- |
| import time | median wall-clock of **7 fresh interpreters**, each running `python -c "import celina_pkg.router"`, **minus** the same measurement for an empty `-c "pass"` so interpreter startup is not counted as Celina's cost |
| idle RSS | `/proc/self/statm` of one child after import / `CelinaRouter()` / one gear0 dispatch, minus bare-interpreter RSS |
| isolation | fresh `HOME` and `CELINA_STORAGE_DIR` per child, `DRY_RUN=1`, `PYTHONDONTWRITEBYTECODE=1` so a stale pycache cannot flatter the result |

A number without its environment is unverifiable, so it is recorded:

```
Python 3.11.2 · Linux-6.1.158+ x86_64 glibc2.36 · 2 vCPU · runner "local"
measured 2026-12-02T10:06Z
```

## Measured on this runner

| Metric | Value | Note |
| --- | --- | --- |
| bare interpreter (baseline) | 12.8 ms | same subprocess path, empty command |
| **import `celina_pkg.router`** | **334.5 ms** | median of 7, baseline subtracted |
| RSS after import | 45.6 MB | over baseline interpreter |
| **RSS after `CelinaRouter()`** | **46.6 MB** | idle, what the daemon costs sitting there |
| RSS after one gear0 request | 46.6 MB | dispatch adds nothing measurable |

The 334 ms import is the honest figure and the reason the storage-init work
mattered: it is paid once, before the first prompt, and it is the whole cost of
"the daemon is up".

## Not measured — and deliberately not estimated

These need hardware that CI does not have. Reporting a figure from a shared
runner vCPU would look authoritative and be wrong about the user's machine, so
each is declared NOT MEASURED:

- GPU / NPU inference latency
- model load and first-token latency (weights are not bundled, by design)
- disk throughput and NVMe mmap behaviour under memory pressure
- wake-from-suspend and thermal behaviour
- end-to-end voice round-trip (needs microphone and speaker)

The tool prints this list on every run so a reader of the output cannot mistake
the absence for zero.

## Budgets

| Budget | Value | Why this value |
| --- | --- | --- |
| import | 2500 ms | 7.5x the measured figure: catches an accidental heavy module-scope import (an order-of-magnitude regression), ignores drift |
| idle RSS | 220 MB | 4.7x measured: catches a leaked model or a loaded dataset |
| RSS after request | 260 MB | catches a per-request leak |

Tight budgets here would fail on a busy CI runner for reasons unrelated to the
code, so these are regression guards, not performance targets. `check_budgets()`
is tested directly: a 99999 ms import and a 99999 MB RSS are both asserted to
produce violations, so the gate is known to fire.
