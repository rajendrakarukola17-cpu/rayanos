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

# Forces the "kernel lacks sched_ext" branch on ANY host, including CI runners
# whose kernels do have sched_ext. See TestSchedExtDegrades.
UNSUPPORTED_SCHED_EXT = "export MACUBUNTU_SCHED_EXT_SYSFS=/nonexistent/sched_ext\n"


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

    # NOTE: these must FORCE the unsupported case. An earlier version relied on
    # the host lacking /sys/kernel/sched_ext; it passed in this sandbox and
    # failed in CI, where the runner kernel HAS sched_ext. The stage's sysfs
    # probe is now injectable via MACUBUNTU_SCHED_EXT_SYSFS, defaulting to the
    # real path, so the degraded branch is exercised on every host.
    def test_missing_sched_ext_warns_but_does_not_fail(self):
        out, warns, fails = _run_stage(
            "32-low-latency-kernel.sh",
            UNSUPPORTED_SCHED_EXT
            + """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
""",
        )
        self.assertIn("sched_ext", out, f"stage 32 did not reach the sched_ext section:\n{out}")
        self.assertIn("sched_ext", warns, f"sched_ext no-op did not reach WARN_FILE (warns={warns!r})")
        self.assertEqual(fails.strip(), "", f"sched_ext no-op recorded a FAILURE: {fails!r}")

    def test_sched_ext_warning_names_the_prerequisite(self):
        out, warns, _ = _run_stage(
            "32-low-latency-kernel.sh",
            UNSUPPORTED_SCHED_EXT
            + """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
""",
        )
        self.assertIn("sched_ext", out, f"stage 32 did not reach the sched_ext section:\n{out}")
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
            'export ENABLE_BTRFS_SNAPPER=true\ndetect_root_fstype() { echo ext4; }\n',
        )
        self.assertIn("Snapper", out, f"stage 45 did not reach the Snapper section:\n{out}")
        self.assertIn("btrfs", warns.lower(), f"Snapper no-op did not reach WARN_FILE (warns={warns!r})")
        self.assertEqual(fails.strip(), "", f"Snapper no-op recorded a FAILURE: {fails!r}")


class TestNoSilentSuccess(unittest.TestCase):
    def test_degraded_feature_never_prints_a_success_tick(self):
        """A feature that did not activate must not be reported with ✅."""
        out, warns, _ = _run_stage(
            "32-low-latency-kernel.sh",
            UNSUPPORTED_SCHED_EXT
            + """
export ENABLE_SCHED_EXT=true
export SCX_SCHEDULER=scx_bpfland
""",
        )
        self.assertIn("sched_ext", out, f"stage 32 did not reach the sched_ext section:\n{out}")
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


class TestBootCriticalWritesAreReversible(unittest.TestCase):
    """WP1(a): a stage that rewrites boot configuration must snapshot it before
    writing, or it must not promise a rollback that cannot restore it.

    NOTE: an earlier draft of this test also asserted that stage 35's s2idle
    probe was an idempotency bug. That was wrong -- the probe is
    `grep -q 'mem_sleep_default=s2idle'`, true only when the token is ALREADY
    present, so the "already contains" message is accurate. The guard was
    removed rather than the code.
    """

    def test_stage35_snapshots_grub_before_writing_it(self):
        text = (MACUBUNTU_DIR / "stages/35-memory-zram.sh").read_text(encoding="utf-8")
        self.assertTrue(
            "snapshot_file /etc/default/grub" in text,
            "stage 35 rewrites /etc/default/grub without snapshotting it first",
        )

    def test_rollback_claim_matches_a_real_capability(self):
        """/etc/default/grub is written by stage 35; snapshot_file supports any
        path, so the stage can and must snapshot it before the write."""
        text = (MACUBUNTU_DIR / "stages/35-memory-zram.sh").read_text(encoding="utf-8")
        if "restore snapshot" in text:
            self.assertTrue(
                "/etc/default/grub" in text and "snapshot_file /etc/default/grub" in text,
                "stage promises rollback for /etc/default/grub but never snapshots it",
            )

    def test_snapshot_precedes_the_grub_write(self):
        """Order matters: a snapshot taken after the write records the
        post-write state and restores the wrong bytes."""
        text = (MACUBUNTU_DIR / "stages/35-memory-zram.sh").read_text(encoding="utf-8")
        snap = text.find("snapshot_file /etc/default/grub")
        self.assertNotEqual(snap, -1, "snapshot of /etc/default/grub missing")
        write = text.find('write_root_file /etc/default/grub')
        self.assertNotEqual(write, -1, "the grub write itself disappeared")
        self.assertLess(snap, write, "snapshot_file comes after the write it protects")


def test_liquorix_refuses_inherited_key_digest_before_installation():
    out, _, failures = _run_stage(
        "32-low-latency-kernel.sh",
        'sudo() { echo "unexpected installer operation"; return 1; }',
        {"ENABLE_LOW_LATENCY_KERNEL": "true", "LOW_LATENCY_KERNEL_CHOICE": "liquorix",
         "KEY_SHA256": "a" * 64},
    )
    assert "No pinned SHA-256 for liquorix-archive-keyring" in failures
    assert "unexpected installer operation" not in out


def test_xanmod_stops_before_apt_if_key_cannot_be_decoded():
    out, _, failures = _run_stage(
        "32-low-latency-kernel.sh",
        """
sudo() { case "$1" in install) return 0;; *) echo "unexpected apt operation"; return 1;; esac; }
curl() { touch "$tmp_key"; }
sha256sum() { echo "$KEY_SHA256  fixture"; }
gpg() { return 1; }
write_root_file() { echo "unexpected source write"; return 1; }
""",
        {"ENABLE_LOW_LATENCY_KERNEL": "true", "LOW_LATENCY_KERNEL_CHOICE": "xanmod"},
    )
    assert "Could not dearmor xanmod-archive-keyring" in failures
    assert "unexpected source write" not in out and "unexpected apt operation" not in out


def test_xanmod_stops_after_failed_apt_update():
    out, _, failures = _run_stage(
        "32-low-latency-kernel.sh",
        """
sudo() {
    case "$*" in
        install*) return 0 ;;
        "apt-get update") return 1 ;;
        *) echo "unexpected install request"; return 1 ;;
    esac
}
curl() { touch "$tmp_key"; }
sha256sum() { echo "$KEY_SHA256  fixture"; }
gpg() { echo "decoded fixture"; }
write_root_file() { cat >/dev/null; }
""",
        {"ENABLE_LOW_LATENCY_KERNEL": "true", "LOW_LATENCY_KERNEL_CHOICE": "xanmod"},
    )
    assert "apt-get update failed for xanmod" in failures
    assert "unexpected install request" not in out and "installed successfully" not in out
