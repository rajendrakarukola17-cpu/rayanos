"""WP2: the VM harness must never report a pass it did not earn.

The harness cannot run in CI (no KVM), so these tests pin the properties that
matter even when nothing executes: the scenario list is complete, a missing
prerequisite is reported as NOT RUN rather than success, and the one scenario
that needs no VM actually runs and passes.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
VM_RUN = MACUBUNTU_DIR / "ops" / "vm" / "vm-run.sh"

REQUIRED_SCENARIOS = {
    "fresh-default-8gb",
    "fresh-macos-only",
    "fresh-power-user",
    "reboot-and-health",
    "feature-enable-disable",
    "upgrade-from-previous-tag",
    "rollback-after-injected-failure",
    "uninstall-and-reinstall",
    "host-prereq-refusal",
}


def _run(*args, env_extra=None):
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(VM_RUN), *args], capture_output=True, text=True, env=env, timeout=180
    )


class TestEvidenceFilesAreRepositorySafe(unittest.TestCase):
    """Evidence is committed, so it must not carry a .log extension.

    The harness originally wrote `<scenario>-console.log` and
    `<scenario>-preflight.log` straight into docs/evidence/, which is tracked.
    A tracked .log violates the repo-hygiene rule and had to be renamed by hand.
    """

    def test_harness_writes_no_dot_log_evidence(self):
        src = (MACUBUNTU_DIR / "ops" / "vm" / "vm-run.sh").read_text()
        offenders = [
            line.strip()
            for line in src.splitlines()
            if ".log" in line and "EVIDENCE_DIR" in line
        ]
        self.assertEqual(offenders, [], f"harness writes .log evidence: {offenders}")

    def test_committed_evidence_contains_no_dot_log_files(self):
        ev = MACUBUNTU_DIR / "docs" / "evidence"
        if not ev.is_dir():
            self.skipTest("no evidence directory")
        stray = [str(p) for p in ev.rglob("*.log")]
        self.assertEqual(stray, [], f"tracked evidence uses .log: {stray}")


class TestHarnessStructure(unittest.TestCase):
    def test_script_is_executable_and_parses(self):
        self.assertTrue(os.access(VM_RUN, os.X_OK), "vm-run.sh is not executable")
        r = subprocess.run(["bash", "-n", str(VM_RUN)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_every_required_scenario_is_offered(self):
        r = _run("--list")
        self.assertEqual(r.returncode, 0, r.stderr)
        offered = set(r.stdout.split())
        self.assertEqual(REQUIRED_SCENARIOS - offered, set(), "scenarios missing from --list")

    def test_dry_run_changes_nothing_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(
                "--scenario", "fresh-default-8gb", "--dry-run",
                env_extra={"EVIDENCE_DIR": f"{tmp}/ev", "VM_DIR": f"{tmp}/vm"},
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("would run", r.stdout)
            self.assertFalse(Path(tmp, "vm").exists(), "dry-run created the VM directory")

    def test_unknown_scenario_fails_loudly(self):
        r = _run("--scenario", "no-such-scenario")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown scenario", r.stderr + r.stdout)

    def test_missing_prerequisites_yield_not_run_not_success(self):
        """With qemu hidden from PATH, a VM scenario must exit 2 (skipped) or 1
        (failed) -- never 0."""
        with tempfile.TemporaryDirectory() as tmp:
            r = _run(
                "--scenario", "fresh-default-8gb",
                env_extra={
                    "EVIDENCE_DIR": f"{tmp}/ev",
                    "VM_DIR": f"{tmp}/vm",
                    # a PATH with only the essentials, deliberately without qemu
                    "PATH": "/usr/bin:/bin",
                },
            )
            self.assertEqual(
                r.returncode, 2, "a skipped scenario must exit 2 (NOT RUN), not 0 or 1"
            )
            combined = r.stdout + r.stderr
            self.assertIn("NOT RUN", combined)
            self.assertIn("not a pass", combined)
            # It must not have begun the work it cannot finish.
            self.assertFalse(
                Path(tmp, "vm").exists(), "harness created VM state despite missing prerequisites"
            )


class TestHostPrereqRefusalScenario(unittest.TestCase):
    def test_refusal_scenario_executes_and_passes_on_this_host(self):
        """This scenario needs no VM. It must really run: the current host is
        unsupported (gates fire) and the stage must create no files."""
        with tempfile.TemporaryDirectory() as tmp:
            r = _run("--scenario", "host-prereq-refusal", env_extra={"EVIDENCE_DIR": tmp})
            matrix = Path(tmp, "matrix.txt")
            self.assertTrue(matrix.exists(), r.stdout + r.stderr)
            row = matrix.read_text()
            self.assertIn("host-prereq-refusal | PASSED", row)


if __name__ == "__main__":
    unittest.main()
