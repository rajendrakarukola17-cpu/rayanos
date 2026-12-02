import subprocess
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
INSTALL_SH = MACUBUNTU_DIR / "install.sh"


class TestInstallCliValidation(unittest.TestCase):
    def test_empty_profile_rejected(self):
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run", "--profile", ""],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid profile name", proc.stderr)

    def test_profile_metacharacters_rejected(self):
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run", "--profile", "default;id"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid profile name", proc.stderr)

    def test_empty_and_bad_only_rejected(self):
        for bad in ("", "20;id", "../etc"):
            proc = subprocess.run(
                ["bash", str(INSTALL_SH), "--dry-run", "--only", bad],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2, f"Expected exit 2 for --only {bad!r}")
            self.assertIn("Invalid stage list for --only", proc.stderr)


if __name__ == "__main__":
    unittest.main()
