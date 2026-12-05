"""Item 7: installer prerequisite reporting (SUPPORTED/DEGRADED/UNSUPPORTED).

The matrix is read-only reporting in core/detect.sh, printed by stage 00.
It must never gate: these tests source the probes directly and check the
vocabulary, completeness, and that a present bwrap changes the verdict.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

MACUBUNTU = Path(__file__).resolve().parent.parent
DETECT = MACUBUNTU / "core" / "detect.sh"
PREFLIGHT = MACUBUNTU / "stages" / "00-preflight.sh"
VALUES = {"SUPPORTED", "DEGRADED", "UNSUPPORTED"}
PROBES = [
    "prereq_sched_ext",
    "prereq_btrfs",
    "prereq_snapper",
    "prereq_grub_btrfs",
    "prereq_bwrap_userns",
    "prereq_landlock",
]


def _run(script: str) -> str:
    r = subprocess.run(
        ["bash", "-c", f'source "{DETECT}"; {script}'],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_each_probe_reports_in_vocabulary():
    for probe in PROBES:
        assert _run(f"{probe}").strip() in VALUES, probe


def test_matrix_lists_all_six_prerequisites():
    out = _run("print_prerequisite_matrix")
    for label in ("sched_ext", "btrfs root", "snapper", "grub-btrfs", "bwrap/userns", "Landlock"):
        assert label in out
    assert "not an active enforcement state" in out


def test_bwrap_presence_changes_verdict(tmp_path):
    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    (fakebin / "bwrap").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fakebin / "bwrap").chmod(0o755)
    out = _run("prereq_bwrap_userns")
    r = subprocess.run(
        ["bash", "-c", f'export PATH="{fakebin}:$PATH"; source "{DETECT}"; prereq_bwrap_userns'],
        capture_output=True, text=True, timeout=60,
    )
    assert r.stdout.strip() in VALUES
    if out.strip() == "UNSUPPORTED":
        assert r.stdout.strip() in {"SUPPORTED", "DEGRADED"}


def test_preflight_prints_the_matrix():
    assert "print_prerequisite_matrix" in PREFLIGHT.read_text(encoding="utf-8")
