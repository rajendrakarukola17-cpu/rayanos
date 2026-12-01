import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
INSTALL_SH = MACUBUNTU_DIR / "features/celina/install.sh"


class TestCelinaInstallerPolicy(unittest.TestCase):
    def test_dry_run_checkout_layout_resolves_all_units(self):
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for unit in ("celina.service", "celina-eventd.service", "celina-daemon.service"):
            self.assertIn(f"would render {unit} from", proc.stdout)

    def test_dry_run_simulated_deb_layout_resolves_all_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            deb_root = Path(tmp) / "usr/share/macubuntu"
            shutil.copytree(MACUBUNTU_DIR / "features/celina", deb_root / "features/celina")
            shutil.copytree(MACUBUNTU_DIR / "system/systemd", deb_root / "system/systemd")
            env = os.environ.copy()
            env["HOME"] = tmp
            proc = subprocess.run(
                ["bash", str(deb_root / "features/celina/install.sh"), "--dry-run"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for unit in ("celina.service", "celina-eventd.service", "celina-daemon.service"):
                self.assertIn(f"would render {unit} from", proc.stdout)

    def test_installer_has_required_and_optional_summary_and_exit_nonzero(self):
        text = INSTALL_SH.read_text(encoding="utf-8")
        self.assertIn("REQUIRED_FAILURES", text)
        self.assertIn("OPTIONAL_WARNINGS", text)
        self.assertIn("warn_optional()", text)
        self.assertIn('if [ "$FAILURES" -gt 0 ]; then', text)


if __name__ == "__main__":
    unittest.main()
