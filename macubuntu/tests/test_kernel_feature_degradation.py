"""WP1(d): kernel-dependent features must degrade to a *documented* no-op.

Charter: "Features that need unavailable kernel support (sched_ext, btrfs
snapshots, grub-btrfs; see macubuntu/ENV_BLOCKERS.md) must auto-detect and
degrade to a documented no-op with a WARN, never a failure and never a silent
success."

Two properties are pinned here:

1. NOT A FAILURE -- a missing kernel feature must not populate $FAILED_FILE,
   because install.sh:524 turns that into a non-zero exit and blocks a working
   install on a host that simply cannot have the feature.
2. NOT SILENT -- it must reach $WARN_FILE, which install.sh:516 always prints in
   a "WARNINGS (non-fatal)" banner. `log_info` alone does not reach that banner,
   so an operator who reads only the summary sees nothing.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent


# A PATH whose `apt-get`/`dpkg`/`apt-cache` are no-ops. Stage 45 calls apt for
# borgbackup/heif-thumbnailer/webp-pixbuf-loader before it reaches the section
# under test; without this the test would run REAL package operations against
# the host. Charter rule 5: no real installs.
_APT_STUBS = {
    # exit 0: the scenario under test is "packages install fine, the KERNEL
    # feature is missing". A failing apt would abort the stage under `set -e`
    # before the section under test is ever reached.
    "apt-get": '#!/usr/bin/env bash\necho "apt-get $* (stubbed, no-op)" >&2\nexit 0\n',
    "apt": '#!/usr/bin/env bash\necho "apt $* (stubbed, no-op)" >&2\nexit 0\n',
    "apt-cache": '#!/usr/bin/env bash\nexit 0\n',
    "dpkg": '#!/usr/bin/env bash\nexit 1\n',
    "dpkg-query": '#!/usr/bin/env bash\nexit 1\n',
    "snapper": '#!/usr/bin/env bash\nexit 1\n',
    "timeshift": '#!/usr/bin/env bash\nexit 0\n',
    "sudo": '#!/usr/bin/env bash\n"$@"\n',
    "systemctl": '#!/usr/bin/env bash\nexit 0\n',
}


def _run_stage(stage, prelude, env_extra=None, timeout=120):
    """Source a stage with the given prelude and return (output, warn, failed)."""
    with tempfile.TemporaryDirectory() as tmp:
        stub_bin = Path(tmp) / "bin"
        stub_bin.mkdir()
        for name, body in _APT_STUBS.items():
            exe = stub_bin / name
            exe.write_text(body, encoding="utf-8")
            exe.chmod(0o755)
        warn_file = Path(tmp) / "warn.list"
        fail_file = Path(tmp) / "failed.list"
        env = os.environ.copy()
        env.update(
            {
                "REPO_DIR": str(MACUBUNTU_DIR),
                "HOME": tmp,
                "WORKDIR": tmp,
                "WARN_FILE": str(warn_file),
                "FAILED_FILE": str(fail_file),
                "MANUAL_FILE": str(Path(tmp) / "manual.list"),
                "DRY_RUN": "0",
                "PATH": f"{stub_bin}:/usr/bin:/bin",
            }
        )
        if env_extra:
            env.update(env_extra)
        script = f"""
set -uo pipefail
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
{prelude}
source "{MACUBUNTU_DIR}/stages/{stage}"
echo "STAGE_RC=$?"
"""
        proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=timeout)
        return (
            proc.stdout + proc.stderr,
            warn_file.read_text(encoding="utf-8") if warn_file.exists() else "",
            fail_file.read_text(encoding="utf-8") if fail_file.exists() else "",
        )


class TestSchedExtDegrades(unittest.TestCase):
    """sched_ext requires CONFIG_SCHED_EXT; /sys/kernel/sched_ext is absent."""

    def test_missing_sched_ext_warns_but_does_not_fail(self):
        out, warns, fails = _run_stage(
            "32-low-latency-kernel.sh",
            """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
# Pretend the kernel has no sched_ext support at all.
[[ -d /sys/kernel/sched_ext ]] && echo "UNEXPECTED: host has sched_ext" >&2
""",
        )
        if "sched_ext" not in out:
            self.skipTest("stage 32 did not reach the sched_ext section in this environment")
        self.assertIn("sched_ext", warns, f"sched_ext no-op did not reach WARN_FILE (warns={warns!r})")
        self.assertEqual(fails.strip(), "", f"sched_ext no-op recorded a FAILURE: {fails!r}")

    def test_sched_ext_warning_names_the_prerequisite(self):
        out, warns, _ = _run_stage(
            "32-low-latency-kernel.sh",
            """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
""",
        )
        if "sched_ext" not in out:
            self.skipTest("stage 32 did not reach the sched_ext section in this environment")
        self.assertRegex(
            warns,
            r"(?i)sched_ext",
            "the warning must name sched_ext so the operator can look it up",
        )
        self.assertRegex(
            warns,
            r"(?i)(kernel|6\.12|CONFIG_SCHED_EXT|ENV_BLOCKERS)",
            "the warning must point at the actual prerequisite, not just say 'skipped'",
        )


class TestBtrfsFeaturesDegrade(unittest.TestCase):
    def test_snapper_on_non_btrfs_warns_not_fails(self):
        out, warns, fails = _run_stage(
            "45-apps-backups-search.sh",
            'export ENABLE_BTRFS_SNAPPER=true',
        )
        if "Snapper" not in out:
            self.skipTest("stage 45 did not reach the Snapper section")
        self.assertIn("btrfs", warns.lower(), f"Snapper no-op did not reach WARN_FILE (warns={warns!r})")
        self.assertEqual(fails.strip(), "", f"Snapper no-op recorded a FAILURE: {fails!r}")


class TestNoSilentSuccess(unittest.TestCase):
    def test_degraded_feature_never_prints_a_success_tick(self):
        """A feature that did not activate must not be reported with ✅."""
        out, warns, _ = _run_stage(
            "32-low-latency-kernel.sh",
            """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
""",
        )
        if "sched_ext" not in out:
            self.skipTest("stage 32 did not reach the sched_ext section")
        for line in out.splitlines():
            if "✅" in line and "sched_ext" in line.lower():
                # Writing config.toml IS a real success; activating a scheduler
                # on an unsupported kernel is not. The latter must never tick.
                self.assertNotRegex(
                    line,
                    r"(?i)(loaded|active|running|enabled)",
                    f"claimed the scheduler is active on an unsupported kernel: {line}",
                )


if __name__ == "__main__":
    unittest.main()
