"""WP1(c): a failed preflight gate must abort clearly and change nothing.

Charter: "Add a hard preflight gate: OS version, architecture, secure boot state,
disk/btrfs/ext4 detection, RAM profile, running as non-root, network
requirements. A failed gate aborts with a clear message and changes nothing."

`preflight_hard_gates` is the single place that policy lives. These tests pin it
directly (one gate at a time) and then prove the end-to-end property: stage 00
exits nonzero and mutates nothing on an unsupported host.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
COMMON = MACUBUNTU_DIR / "core/common.sh"


def _gate(stubs):
    """Run preflight_hard_gates with detector functions stubbed.

    `stubs` maps detector name -> shell body. Anything not stubbed keeps the
    real (read-only) detection.
    """
    # NOTE: `{ cmd }` is not valid bash -- the body needs a terminator, so `; }`.
    user_fn = "\n".join(f"{k}() {{ {v}; }}" for k, v in stubs.items())
    script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
source "{COMMON}"
init_defaults
{user_fn}
MACUBUNTU_SKIP_GATES="${{MACUBUNTU_SKIP_GATES:-}}"
preflight_hard_gates
echo "GATES_RC=$?"
"""
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True)


def _good(**overrides):
    """Stubs describing a fully supported host; override to break one gate."""
    base = {
        "detect_ubuntu_version": 'echo "26.04"',
        "detect_ram_gb": "echo 16",
        "detect_disk_free_gb": "echo 200",
        "detect_root_fstype": 'echo "ext4"',
        "uname": 'if [[ "$1" == "-m" ]]; then echo "x86_64"; else /usr/bin/uname "$@"; fi',
        "id": 'if [[ "$1" == "-u" ]]; then echo "1000"; else /usr/bin/id "$@"; fi',
    }
    base.update(overrides)
    return base


class TestVerGe(unittest.TestCase):
    def _ver_ge(self, a, b):
        r = subprocess.run(
            ["bash", "-c", f'source "{COMMON}"; ver_ge "{a}" "{b}" && echo YES || echo NO'],
            capture_output=True,
            text=True,
        )
        return r.stdout.strip() == "YES"

    def test_ordering_and_equal_versions(self):
        self.assertTrue(self._ver_ge("26.04", "24.04"))
        self.assertTrue(self._ver_ge("24.04", "24.04"))
        self.assertFalse(self._ver_ge("22.04", "24.04"))
        self.assertFalse(self._ver_ge("12", "24.04"))

    def test_trailing_zero_fields_are_equal(self):
        # "26.4" and "26.04" must compare equal; "6.8" == "6.8.0".
        self.assertTrue(self._ver_ge("26.4", "26.04"))
        self.assertTrue(self._ver_ge("26.04", "26.4"))
        self.assertTrue(self._ver_ge("6.8", "6.8.0"))
        self.assertFalse(self._ver_ge("6.8", "6.9"))

    def test_double_digit_fields_compare_numerically(self):
        # 10 > 9: a string compare would get this wrong.
        self.assertTrue(self._ver_ge("26.10", "26.9"))
        self.assertFalse(self._ver_ge("26.9", "26.10"))


class TestHardGates(unittest.TestCase):
    def test_supported_host_passes_all_gates(self):
        r = _gate(_good())
        self.assertIn("GATES_RC=0", r.stdout, r.stdout + r.stderr)
        self.assertIn("All hard preflight gates passed", r.stdout)

    def test_old_ubuntu_aborts(self):
        r = _gate(_good(**{"detect_ubuntu_version": 'echo "22.04"'}))
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("unsupported Ubuntu version: 22.04", r.stderr)
        self.assertIn("NOTHING HAS BEEN CHANGED", r.stderr)

    def test_unknown_ubuntu_aborts(self):
        r = _gate(_good(**{"detect_ubuntu_version": 'echo "unknown"'}))
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("cannot determine Ubuntu version", r.stderr)

    def test_unsupported_arch_aborts(self):
        r = _gate(
            _good(
                **{
                    "uname": 'if [[ "$1" == "-m" ]]; then echo "i686"; else /usr/bin/uname "$@"; fi'
                }
            )
        )
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("unsupported architecture: i686", r.stderr)

    def test_low_ram_aborts(self):
        r = _gate(_good(**{"detect_ram_gb": "echo 4"}))
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("insufficient RAM: 4 GB", r.stderr)

    def test_starved_disk_aborts(self):
        r = _gate(_good(**{"detect_disk_free_gb": "echo 2"}))
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("insufficient free disk: 2 GB", r.stderr)

    def test_low_disk_is_advisory_not_fatal(self):
        """20GB is a notice, not a gate: CI runners carry ~14GB free and a hard
        floor there would refuse a supported host. The install must proceed."""
        r = _gate(_good(**{"detect_disk_free_gb": "echo 14"}))
        self.assertIn("GATES_RC=0", r.stdout, r.stdout + r.stderr)
        self.assertIn("Low disk: 14 GB free", r.stderr)
        self.assertIn("All hard preflight gates passed", r.stdout)

    def test_unsupported_root_fstype_aborts(self):
        r = _gate(_good(**{"detect_root_fstype": 'echo "vfat"'}))
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("unsupported root filesystem: vfat", r.stderr)

    def test_running_as_root_aborts(self):
        r = _gate(
            _good(
                **{"id": 'if [[ "$1" == "-u" ]]; then echo "0"; else /usr/bin/id "$@"; fi'}
            )
        )
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("running as root", r.stderr)

    def test_multiple_failures_are_all_reported(self):
        r = _gate(
            _good(
                **{
                    "detect_ubuntu_version": 'echo "20.04"',
                    "detect_ram_gb": "echo 2",
                    "detect_root_fstype": 'echo "vfat"',
                }
            )
        )
        self.assertIn("GATES_RC=1", r.stdout)
        self.assertIn("3 preflight gate(s) failed", r.stderr)

    def test_override_is_loud_not_silent(self):
        """A gate skip must announce itself, so an override can never be a
        quiet bypass on a production host."""
        r = subprocess.run(
            [
                "bash",
                "-c",
                f'''set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export MACUBUNTU_SKIP_GATES="OS RAM"
source "{COMMON}"
init_defaults
detect_ubuntu_version() {{ echo "20.04"; }}
detect_ram_gb() {{ echo 2; }}
detect_disk_free_gb() {{ echo 200; }}
detect_root_fstype() {{ echo "ext4"; }}
uname() {{ if [[ "$1" == "-m" ]]; then echo "x86_64"; else /usr/bin/uname "$@"; fi; }}
id() {{ if [[ "$1" == "-u" ]]; then echo "1000"; else /usr/bin/id "$@"; fi; }}
preflight_hard_gates
echo "GATES_RC=$?"
''',
            ],
            capture_output=True,
            text=True,
        )
        self.assertIn("GATES_RC=0", r.stdout, r.stdout + r.stderr)
        self.assertIn("GATE OVERRIDE", r.stderr)
        self.assertIn("'OS'", r.stderr)
        self.assertIn("'RAM'", r.stderr)


class TestStage00AbortsBeforeMutation(unittest.TestCase):
    """End-to-end: the real stage 00 must exit nonzero and create nothing when a
    gate fails.

    The host is forced to be unsupported rather than assumed to be: an earlier
    version of this test simply ran stage 00 on whatever machine ran the suite.
    It passed in a 3.11 sandbox that self-reports as Ubuntu 12 / 4 GB and failed
    in CI, where the runner is Ubuntu 24.04 / 16 GB and every gate legitimately
    passes. The gates are stubbed here so the assertion holds everywhere.
    """

    def _run_stage00(self, tmp: Path):
        stub = Path(tmp) / "stub.sh"
        stub.write_text(
            # Only the version detector is stubbed; everything else is real.
            "detect_ubuntu_version() { echo 20.04; }\n",
            encoding="utf-8",
        )
        home = Path(tmp) / "home"
        home.mkdir(exist_ok=True)
        workdir = Path(tmp) / "work"
        workdir.mkdir(exist_ok=True)
        env = os.environ.copy()
        env.update(
            {
                "HOME": str(home),
                "WORKDIR": str(workdir),
                "REPO_DIR": str(MACUBUNTU_DIR),
                "DRY_RUN": "1",
            }
        )
        env.pop("MACUBUNTU_SKIP_GATES", None)
        # Prepend a dir holding a `lsb_release` stub that reports 20.04, so the
        # real detect_ubuntu_version() returns an unsupported version.
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir(exist_ok=True)
        lsb = bin_dir / "lsb_release"
        lsb.write_text("#!/usr/bin/env bash\necho 20.04\n", encoding="utf-8")
        lsb.chmod(0o755)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        before = {p for p in home.rglob("*")}
        r = subprocess.run(
            ["bash", f"{MACUBUNTU_DIR}/stages/00-preflight.sh"],
            capture_output=True,
            text=True,
            env=env,
            timeout=180,
        )
        after = {p for p in home.rglob("*")}
        return r, before, after

    def test_stage00_exits_nonzero_and_writes_nothing_on_unsupported_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, before, after = self._run_stage00(Path(tmp))
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PREFLIGHT GATE FAILED", r.stderr)
            self.assertIn("unsupported Ubuntu version", r.stderr)
            self.assertEqual(
                after - before, set(), f"stage 00 created files despite a failed gate: {after - before}"
            )


if __name__ == "__main__":
    unittest.main()
