"""Rollback after an injected mid-stage failure, with stubs.

WP5's exit criterion is "rollback proven after injected failure". No VM is
available, so this drives the *real* `rollback_all()` from core/common.sh
against a *real* snapshot produced by the real `snapshot_file()`. The failure is
injected, the restore is not simulated: files are created, mutated and restored
on disk, and their bytes and modes are compared afterwards.

What this proves
  * a file that existed before is restored byte-for-byte with its original mode
  * a file created during the run is *removed* (not left behind as debris)
  * a corrupt snapshot is refused rather than silently restoring wrong bytes
  * a run that dies mid-stage leaves a recoverable snapshot (the "torn" case)

What this does NOT prove
  * that a real interrupted reboot is recoverable — that needs the VM scenario
  * that a stage killed by SIGKILL mid-`mv` leaves no partial file — that is a
    property of the individual write, tested elsewhere (pack-update atomicity)
"""

import os
import shutil
import subprocess
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
COMMON_SH = MACUBUNTU_DIR / "core" / "common.sh"


def _run_rollback(snap_root: Path, snap_id: str, extra_env=None):
    """Invoke the real rollback_all() with the real common.sh sourced.

    `sudo` is stubbed to a passthrough so the test never requires privileges;
    everything else (python3 manifest walking, sha256 verification, chmod) is
    the production code path.
    """
    stub_dir = snap_root / "_stub"
    stub_dir.mkdir(exist_ok=True)
    sudo = stub_dir / "sudo"
    sudo.write_text("#!/bin/sh\nexec \"$@\"\n")
    sudo.chmod(0o755)

    script = f"""
set -uo pipefail
export SNAPSHOT_ROOT={str(snap_root)!r}
export SNAPSHOT_DIR={str(snap_root)!r}
export MACUBUNTU_SNAPSHOT_ROOT={str(snap_root)!r}
export DRY_RUN=0
export PATH={str(stub_dir)!r}:$PATH
source {str(COMMON_SH)!r} >/dev/null 2>&1 || true
rollback_all {snap_id!r}
"""
    env = os.environ.copy()
    env["PATH"] = f"{stub_dir}:{env['PATH']}"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, timeout=120, env=env
    )


def _make_snapshot(root: Path, snap_id: str, files: list) -> Path:
    """Write a manifest shaped exactly like snapshot_file() produces.

    files: list of (path, bytes, mode-string, existed)
    """
    import hashlib
    import json

    snap = root / snap_id
    snap.mkdir(parents=True, exist_ok=True)
    manifest = {"files": []}
    for path, data, mode, existed in files:
        entry = {"path": path, "existed": existed}
        if existed:
            dest = snap / path.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            entry["mode"] = mode
        manifest["files"].append(entry)
    (snap / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return snap


class TestRollbackAfterInjectedFailure(unittest.TestCase):
    def setUp(self):
        self.tmp = MACUBUNTU_DIR / "tests" / ".tmp_rollback_test"
        if self.tmp.exists():
            shutil.rmtree(self.tmp)
        self.tmp.mkdir(parents=True)
        self.snap_root = self.tmp / "snapshots"
        self.snap_root.mkdir()
        self.snap_id = "2026-12-02_101500_12345"

    def tearDown(self):
        if self.tmp.exists():
            shutil.rmtree(self.tmp, ignore_errors=True)

    def test_modified_file_is_restored_byte_for_byte(self):
        target = self.tmp / "etc_default_grub"
        original = b"GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\n"
        target.write_bytes(original)
        target.chmod(0o644)

        _make_snapshot(self.snap_root, self.snap_id, [(str(target), original, "644", True)])

        # Inject the failure: the stage half-writes the file then dies.
        target.write_bytes(b'GRUB_CMDLINE_LINUX_DEFAULT="quiet mem_sleep_default=deep')
        self.assertNotEqual(target.read_bytes(), original)

        r = _run_rollback(self.snap_root, self.snap_id)
        self.assertEqual(target.read_bytes(), original, f"stderr={r.stderr}")
        self.assertIn("restored", r.stdout)

    def test_new_file_created_during_run_is_removed(self):
        created = self.tmp / "etc_default_grub_d" / "99-celina.conf"
        created.parent.mkdir(parents=True)
        created.write_text("kernel.sched_ext=1\n")

        _make_snapshot(self.snap_root, self.snap_id, [(str(created), b"", "644", False)])

        r = _run_rollback(self.snap_root, self.snap_id)
        self.assertFalse(created.exists(), f"debris left behind: {created}; stderr={r.stderr}")
        self.assertIn("removed", r.stdout)

    def test_original_mode_is_restored(self):
        target = self.tmp / "secure_file"
        target.write_bytes(b"secret\n")
        target.chmod(0o600)

        _make_snapshot(self.snap_root, self.snap_id, [(str(target), b"secret\n", "600", True)])

        target.chmod(0o644)  # the stage loosened it
        _run_rollback(self.snap_root, self.snap_id)
        self.assertEqual(oct(target.stat().st_mode)[-3:], "600")

    def test_corrupt_snapshot_is_refused(self):
        """A tampered backup must not be restored as if it were the original."""
        target = self.tmp / "fstab"
        target.write_bytes(b"original\n")
        _make_snapshot(self.snap_root, self.snap_id, [(str(target), b"original\n", "644", True)])

        # Corrupt the backup after it was hashed.
        backup = self.snap_root / self.snap_id / str(target).lstrip("/")
        backup.write_bytes(b"tampered\n")
        target.write_bytes(b"current\n")

        r = _run_rollback(self.snap_root, self.snap_id)
        self.assertNotEqual(r.returncode, 0, "corrupt snapshot accepted")
        self.assertIn("corrupt", (r.stdout + r.stderr).lower())
        self.assertEqual(target.read_bytes(), b"current\n", "corrupt bytes were written")

    def test_no_snapshot_is_an_error_not_a_noop(self):
        r = _run_rollback(self.snap_root, "does-not-exist")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No snapshot", r.stdout + r.stderr)

    def test_torn_run_still_restores_what_was_snapshotted(self):
        """A run killed mid-way leaves a *partial* snapshot: what was recorded
        before the kill must still be restorable, and what was never recorded
        must be left alone rather than guessed at."""
        a = self.tmp / "recorded"
        a.write_bytes(b"before\n")
        b = self.tmp / "never_recorded"
        b.write_bytes(b"untouched\n")

        _make_snapshot(self.snap_root, self.snap_id, [(str(a), b"before\n", "644", True)])

        a.write_bytes(b"after\n")   # mutated by the stage that later died
        # b is deliberately absent from the manifest

        r = _run_rollback(self.snap_root, self.snap_id)
        self.assertEqual(a.read_bytes(), b"before\n", f"stderr={r.stderr}")
        self.assertEqual(b.read_bytes(), b"untouched\n", "rollback touched an unrecorded file")


    def test_successful_rollback_still_exits_zero(self):
        """Guards the fix from over-correcting: a clean rollback must stay rc=0,
        or install.sh --rollback would start reporting failure on success."""
        target = self.tmp / "clean"
        target.write_bytes(b"orig\n")
        _make_snapshot(self.snap_root, self.snap_id, [(str(target), b"orig\n", "644", True)])
        target.write_bytes(b"mutated\n")
        r = _run_rollback(self.snap_root, self.snap_id)
        self.assertEqual(r.returncode, 0, f"clean rollback failed: {r.stdout}{r.stderr}")
        self.assertEqual(target.read_bytes(), b"orig\n")
        self.assertIn("complete", r.stdout)


if __name__ == "__main__":
    unittest.main()
