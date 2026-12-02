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

    def test_unmatched_only_rejected(self):
        """An unmatched --only selector is a usage error, not a no-op install.

        Asserts exit 2 and that the message names the offending selector. The
        wording changed when per-selector validation landed (32066af): the old
        text was "No stages matched your filter", emitted from the
        nothing-selected branch *after* stage selection, which meant a mixed
        list like `--only 00,999` ran stage 00 first and reported that exit 1
        instead of refusing the typo. Matching the selector, not the sentence,
        keeps this test about the contract rather than about copy.
        """
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run", "--profile", "macos-only", "--only", "999"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid --only", proc.stderr)
        self.assertIn("999", proc.stderr)

    def test_partially_unmatched_only_list_is_rejected(self):
        """A list with one valid and one typo'd selector must not half-run."""
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run", "--profile", "macos-only", "--only", "00,999"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 2, f"mixed list accepted (rc={proc.returncode})")
        self.assertIn("999", proc.stderr)

    def test_name_and_nickname_metacharacters_rejected(self):
        for flag in ("--name", "--nickname"):
            for bad in ("", "Celina;id", "Celina$(id)", "Celina|cat"):
                proc = subprocess.run(
                    ["bash", str(INSTALL_SH), "--dry-run", flag, bad],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 2, f"Expected exit 2 for {flag} {bad!r}")

    def test_invalid_target_user_rejected(self):
        import os

        env = os.environ.copy()
        env["TARGET_USER"] = "bad;user"
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run", "--profile", "macos-only"],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Invalid TARGET_USER", proc.stderr)


if __name__ == "__main__":
    unittest.main()
