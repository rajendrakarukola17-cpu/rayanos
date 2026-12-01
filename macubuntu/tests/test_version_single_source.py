import shutil
import subprocess
import tempfile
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

    def test_read_version_sh_from_different_cwd(self):
        out = subprocess.check_output(
            ["bash", "-c", f'source "{MACUBUNTU_DIR}/tools/lib/read_version.sh" && read_release_semver "{MACUBUNTU_DIR}"'],
            cwd="/tmp",
            text=True,
        ).strip()
        self.assertEqual(out, "4.4.0")

    def test_read_version_sh_from_simulated_deb_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            deb_root = Path(tmp) / "usr/share/macubuntu"
            (deb_root / "tools/lib").mkdir(parents=True)
            shutil.copy2(MACUBUNTU_DIR / "version.toml", deb_root / "version.toml")
            shutil.copy2(MACUBUNTU_DIR / "tools/lib/read_version.sh", deb_root / "tools/lib/read_version.sh")
            out = subprocess.check_output(
                ["bash", "-c", f'source "{deb_root}/tools/lib/read_version.sh" && read_release_semver "{deb_root}"'],
                cwd=tmp,
                text=True,
            ).strip()
            self.assertEqual(out, "4.4.0")

    def test_read_version_fails_when_absent_or_malformed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # Missing version.toml
            proc = subprocess.run(
                ["bash", str(MACUBUNTU_DIR / "tools/lib/read_version.sh"), str(tdir)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("missing", proc.stderr)

            # Absent [release].semver
            (tdir / "version.toml").write_text('[celina]\nversion = "4.4"\n', encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(MACUBUNTU_DIR / "tools/lib/read_version.sh"), str(tdir)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("absent", proc.stderr)

            # Malformed [release].semver
            (tdir / "version.toml").write_text('[release]\nsemver = "not-a-semver"\n', encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(MACUBUNTU_DIR / "tools/lib/read_version.sh"), str(tdir)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("malformed", proc.stderr)

    def test_version_toml_release_and_celina_sections(self):
        content = (MACUBUNTU_DIR / "version.toml").read_text(encoding="utf-8")
        self.assertRegex(content, r'(?ms)^\[release\].*?^semver\s*=\s*"4\.4\.0"')
        self.assertRegex(content, r'(?ms)^\[celina\].*?^version\s*=\s*"4\.4"')

    def test_build_scripts_use_and_ship_read_version_sh(self):
        for script in ("tools/build-release.sh", "tools/build-deb.sh"):
            text = (MACUBUNTU_DIR / script).read_text(encoding="utf-8")
            self.assertIn("lib/read_version.sh", text, f"{script} must source lib/read_version.sh")
            self.assertIn("read_release_semver", text, f"{script} must call read_release_semver")
        deb_text = (MACUBUNTU_DIR / "tools/build-deb.sh").read_text(encoding="utf-8")
        self.assertRegex(deb_text, r"for item in .*tools")


if __name__ == "__main__":
    unittest.main()
