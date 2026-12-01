import re
import subprocess
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent


class TestVersionSingleSource(unittest.TestCase):
    def test_read_version_sh_returns_4_4_0(self):
        out = subprocess.check_output(
            ["bash", str(MACUBUNTU_DIR / "tools/lib/read_version.sh"), str(MACUBUNTU_DIR)],
            text=True,
        ).strip()
        self.assertEqual(out, "4.4.0")

    def test_version_toml_release_and_celina_sections(self):
        content = (MACUBUNTU_DIR / "version.toml").read_text(encoding="utf-8")
        self.assertRegex(content, r'(?ms)^\[release\].*?^semver\s*=\s*"4\.4\.0"')
        self.assertRegex(content, r'(?ms)^\[celina\].*?^version\s*=\s*"4\.4"')

    def test_build_scripts_use_read_version_sh(self):
        for script in ("tools/build-release.sh", "tools/build-deb.sh"):
            text = (MACUBUNTU_DIR / script).read_text(encoding="utf-8")
            self.assertIn("lib/read_version.sh", text, f"{script} must source lib/read_version.sh")
            self.assertIn("read_release_semver", text, f"{script} must call read_release_semver")


if __name__ == "__main__":
    unittest.main()
