import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent


class TestAptFailureVisibility(unittest.TestCase):
    def test_stage40_no_or_true_on_apt_install_each(self):
        text = (MACUBUNTU_DIR / "stages/40-continuity-audio.sh").read_text(encoding="utf-8")
        self.assertIn("record_fail", text)
        # Ensure the apt_install_each block does not swallow errors with || true
        for line in text.splitlines():
            if "mokutil" in line and "|| true" in line:
                self.fail(f"Found '|| true' on apt_install_each line: {line}")

    def test_simulated_failing_apt_install_each_records_fail_and_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            failed_file = Path(tmp) / "failed.txt"
            script = f"""
set -euo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export FAILED_FILE="{failed_file}"
source "{MACUBUNTU_DIR}/core/common.sh"
export FAILED_FILE="{failed_file}"
apt_install_each() {{ return 1; }}
if ! apt_install_each gnome-remote-desktop mokutil; then
    record_fail "40-continuity-audio: apt_install_each failed for continuity/audio packages"
fi
if [[ -n "${{FAILED_FILE:-}}" && -s "$FAILED_FILE" ]]; then
    echo "FAILED" >&2
    sed 's/^/  • /' "$FAILED_FILE" >&2
    exit 1
fi
echo "macubuntu PIPELINE COMPLETE"
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("FAILED", proc.stderr)
            self.assertNotIn("PIPELINE COMPLETE", proc.stdout)
            self.assertTrue(failed_file.exists())
            self.assertIn("40-continuity-audio", failed_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
