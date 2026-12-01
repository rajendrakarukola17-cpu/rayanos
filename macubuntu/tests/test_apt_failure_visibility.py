import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent


class TestAptFailureVisibility(unittest.TestCase):
    def test_stage40_no_or_true_on_apt_install_each(self):
        text = (MACUBUNTU_DIR / "stages/40-continuity-audio.sh").read_text(encoding="utf-8")
        self.assertIn("record_fail", text)
        for line in text.splitlines():
            if "mokutil" in line and "|| true" in line:
                self.fail(f"Found '|| true' on apt_install_each line: {line}")

    def test_apt_install_each_reports_failure_instead_of_always_succeeding(self):
        """`apt_install_each` must return nonzero when any package failed.

        It used to end on the `done` of its loop, so it returned 0 even when
        every package failed. That made the `|| record_manual "install X
        manually"` fallbacks in stages 40/55 dead code, and made the
        `if ! apt_install_each ... then record_fail ... fi` guard at
        stages/40-continuity-audio.sh:119 unreachable.

        Note what this test does NOT claim: the installer's exit code was
        already correct before this fix, because `record_fail` populates
        $FAILED_FILE and install.sh:524 turns that into `exit 1`. The bug was
        unreachable fallback branches, not a swallowed exit status.
        """
        script = f"""
set -uo pipefail
export DRY_RUN=0
export WORKDIR="$(mktemp -d)"
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state

apt_install() {{ return 100; }}          # every package fails
apt_install_each a b >/dev/null 2>&1
echo "all_fail=$?"

apt_install() {{ return 0; }}            # every package installs
apt_install_each a b >/dev/null 2>&1
echo "all_ok=$?"

apt_install() {{ [[ "$1" == "a" ]]; }}   # first installs, second fails
apt_install_each a b >/dev/null 2>&1
echo "partial=$?"

apt_install() {{ return 100; }}
if ! apt_install_each a >/dev/null 2>&1; then echo "guard=fires"; else echo "guard=dead"; fi
""".replace('"$(mktemp -d)"', "$(mktemp -d)")
        proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        # `partial` must be 1: `[[ ... ]]` returning false without a bare
        # `return` still yields 1 from the function, which is what we want.
        self.assertIn("all_fail=1", proc.stdout, proc.stderr)
        self.assertIn("all_ok=0", proc.stdout, proc.stderr)
        self.assertIn("partial=1", proc.stdout, proc.stderr)
        self.assertIn("guard=fires", proc.stdout, proc.stderr)

    def test_real_stage40_with_failing_apt_records_fail_and_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            # Stub sudo, apt-get, dpkg, apt-cache so apt_install_each fails
            for name, body in {
                "sudo": '#!/usr/bin/env bash\n"$@"\n',
                "apt-get": '#!/usr/bin/env bash\necho "E: Unable to locate package $*" >&2\nexit 100\n',
                "dpkg": '#!/usr/bin/env bash\nexit 1\n',
                "apt-cache": '#!/usr/bin/env bash\nexit 0\n',
                "flatpak": '#!/usr/bin/env bash\nexit 0\n',
                "systemctl": '#!/usr/bin/env bash\nexit 0\n',
            }.items():
                p = bin_dir / name
                p.write_text(body, encoding="utf-8")
                p.chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
            env["HOME"] = tmp
            env["WORKDIR"] = tmp
            env["SNAPSHOT_ROOT"] = f"{tmp}/snapshots"

            script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export ENABLE_GSCONNECT=false
export ENABLE_PERSISTENT_CONTINUITY_CAM=false
export ENABLE_BLUETOOTH_AUDIO_FIX=false
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
copy_root_file() {{ return 0; }}
echo "FAILED_FILE=$FAILED_FILE"
source "{MACUBUNTU_DIR}/stages/40-continuity-audio.sh"
if [[ -n "${{FAILED_FILE:-}}" && -s "$FAILED_FILE" ]]; then
    echo "FAILED" >&2
    sed 's/^/  • /' "$FAILED_FILE" >&2
    exit 1
fi
echo "macubuntu PIPELINE COMPLETE"
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn(f"FAILED_FILE={tmp}/failed.list", proc.stdout)
            self.assertIn("FAILED", proc.stderr)
            self.assertIn("apt: gnome-remote-desktop", proc.stderr)
            self.assertIn("apt: mokutil", proc.stderr)
            self.assertNotIn("PIPELINE COMPLETE", proc.stdout)


if __name__ == "__main__":
    unittest.main()
