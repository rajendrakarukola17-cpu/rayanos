#!/usr/bin/env python3
"""8 GB model-switch measurement under memory pressure (Agent 1, Round 2).

HARDWARE-ONLY: run on the clean 8 GB Ubuntu 26.04 target (the G4 host), NOT in
CI or this sandbox. pytest does not collect it (name is not test_*.py).

This complements — does not duplicate — Agent 5's G4-4
(`macubuntu/tools/vm-verification-checklist.sh::run_memory_pressure`, which
owns the 1 s RSS/swap/PSI CSV sampling and the 60-minute soak). This script is
the *model-switch driver + pass-criteria evaluator*: it performs the exact
Main Brain -> sleep() -> specialist(load on a separate port) -> unload() ->
wake() sequence via the production classes while sampling memory every second,
then prints PASS/FAIL per criterion.

Usage on the 8 GB host:
    cd ~/rayanos/macubuntu
    PYTHONPATH=features/celina python3 tests/acceptance/measure_8gb_model_switch.py \
        --csv /tmp/8gb-switch-$(date -u +%Y%m%dT%H%M%SZ).csv

Requires: installed llama-server binary, models/ populated (see models/README.md).
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parents[2] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


def sample_row(ts: float) -> dict[str, object]:
    """One second of memory telemetry (same fields as G4-4's sampler)."""
    mem_avail_mb = swap_used_mb = psi_some = -1.0
    llama_rss_kb = 0
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    mem_avail_mb = int(line.split()[1]) / 1024
                    break
    except OSError:
        pass
    try:
        out = subprocess.run(["free", "-m"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            if line.startswith("Swap:"):
                swap_used_mb = float(line.split()[2])
                break
    except Exception:
        pass
    try:
        with open("/proc/pressure/memory", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("some"):
                    for tok in line.split():
                        if tok.startswith("avg10="):
                            psi_some = float(tok[6:])
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["ps", "-C", "llama-server", "-o", "rss="], capture_output=True, text=True, timeout=5
        ).stdout
        llama_rss_kb = sum(int(x) for x in out.split())
    except Exception:
        pass
    return {
        "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)),
        "mem_avail_mb": round(mem_avail_mb, 1),
        "swap_used_mb": swap_used_mb,
        "psi_some_avg10": psi_some,
        "llama_rss_kb": llama_rss_kb,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--csv", required=False, default=None, help="output CSV path (required unless --dry-run)"
    )
    ap.add_argument(
        "--duration", type=float, default=90.0, help="sampling window around the switch (s)"
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print the planned measurement and exit 0 without starting any "
        "process, binding any port, or creating any file (zero side effects)",
    )
    args = ap.parse_args()

    if args.dry_run:
        # Zero-side-effect rehearsal: no subprocess, no socket, no file.
        print("[dry-run] would verify llama-server binary + sha256 (runbook step 0)")
        print("[dry-run] would detect RAM tier via detect_ram_tier() and require 8GB")
        print(
            "[dry-run] would sample ts,mem_avail_mb,swap_used_mb,psi_some_avg10,llama_rss_kb every 1s"
        )
        print(
            "[dry-run] would drive: Main Brain load -> sleep() -> specialist load on a free port -> unload() -> wake()"
        )
        print(f"[dry-run] would write CSV to: {args.csv or '<none specified>'}")
        print(
            "[dry-run] pass criteria: sleep frees >=70% llama RSS; 0 orphan llama-server PIDs; PSI some avg10 < 10; wake verified"
        )
        print("[dry-run] OK: no processes started, no ports bound, no files created")
        return 0
    if not args.csv:
        ap.error("--csv is required unless --dry-run")

    from celina_pkg import llama_server, main_brain

    results: list[tuple[str, bool, str]] = []
    samples: list[dict[str, object]] = []
    stop = threading.Event()

    def sampler() -> None:
        while not stop.is_set():
            samples.append(sample_row(time.time()))
            stop.wait(1.0)

    brain = main_brain.MainBrain()  # auto tier; on the 8 GB host this is "8GB"
    print(f"tier={brain.tier} model={brain.model_path}")
    results.append(("tier is 8GB on target host", brain.tier == "8GB", brain.tier))

    t = threading.Thread(target=sampler, daemon=True)
    t.start()
    try:
        # 1. Main Brain loads (production path: start_ready on its own server)
        server = llama_server.LlamaServer(port=8082)
        try:
            server.load(brain.model_path, ready_timeout=180)
            results.append(("main brain load", True, "ready"))
        except Exception as exc:
            results.append(("main brain load", False, str(exc)))
            raise SystemExit("main brain failed to load; aborting measurement")
        rss_loaded = next((s["llama_rss_kb"] for s in reversed(samples)), 0)

        # 2. sleep() — must be verified (RY-01/RY-07: False on failure)
        slept = server.sleep()
        time.sleep(3)  # let eviction land
        rss_slept = next((s["llama_rss_kb"] for s in reversed(samples)), 0)
        results.append(("sleep() verified True", slept is True, f"is_asleep={server.is_asleep()}"))
        if rss_loaded > 0:
            freed_pct = 100.0 * (1.0 - rss_slept / rss_loaded)
            results.append(
                ("sleep frees >= 70% of llama RSS", freed_pct >= 70.0, f"freed={freed_pct:.1f}%")
            )

        # 3. specialist on a SEPARATE port (never 8080), then unload + wake
        spec = llama_server.LlamaServer(port=llama_server.free_port())
        spec_model = "models/qwen3-1.7b.gguf"  # smallest specialist; adjust if absent
        if not (Path("models") / Path(spec_model).name).exists() and not Path(spec_model).exists():
            spec_model = brain.model_path  # fall back to the main model file if present
        try:
            spec.load(spec_model, ready_timeout=180)
            results.append(("specialist load on separate port", True, f"port={spec.port}"))
        except Exception as exc:
            results.append(("specialist load on separate port", False, str(exc)))
        finally:
            spec.unload()
            results.append(("specialist unload confirmed", spec.state == "stopped", spec.state))
        woke = server.wake()
        results.append(("main brain wake() verified True", woke is True, f"state={server.state}"))
        server.unload()
    finally:
        stop.set()
        t.join(timeout=2)
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(
                fh,
                fieldnames=[
                    "ts_utc",
                    "mem_avail_mb",
                    "swap_used_mb",
                    "psi_some_avg10",
                    "llama_rss_kb",
                ],
            )
            w.writeheader()
            w.writerows(samples)

    # pass criteria (aligned with G4-4's, evaluated here on the switch window)
    orphan = subprocess.run(
        ["pgrep", "-x", "llama-server"], capture_output=True, text=True
    ).stdout.split()
    results.append(("0 orphan llama-server PIDs after switch", not orphan, f"pids={orphan}"))
    psi_max = max(
        (s["psi_some_avg10"] for s in samples if isinstance(s["psi_some_avg10"], float)), default=-1
    )
    results.append(("PSI some avg10 stays < 10 during switch", 0 <= psi_max < 10, f"max={psi_max}"))
    oom = subprocess.run(
        ["systemd-oomdctl", "--json=short"], capture_output=True, text=True
    )  # informational only
    print(f"[info] oomd state: {oom.stdout.strip()[:200]}")

    print(f"\nCSV written to {args.csv} ({len(samples)} samples)")
    ok = True
    for name, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  ({detail})")
        ok = ok and passed
    print("OVERALL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
