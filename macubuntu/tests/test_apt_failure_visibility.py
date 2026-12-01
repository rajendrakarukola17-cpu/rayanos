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
