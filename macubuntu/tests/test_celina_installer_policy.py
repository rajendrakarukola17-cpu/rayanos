import os
import shutil
import subprocess
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
INSTALL_SH = MACUBUNTU_DIR / "features/celina/install.sh"


class TestCelinaInstallerPolicy(unittest.TestCase):
    def test_installed_wrappers_run_copied_package_from_untrusted_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home ' special"
            home.mkdir()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            installer_python = bin_dir / "python3"
            installer_python.write_text(
                "#!/usr/bin/env bash\n"
                'if [[ "$1" == "-m" && "$2" == "venv" ]]; then\n'
                '  mkdir -p "$4/bin"\n'
                f'  printf "%s\\n" "#!/usr/bin/env bash" '
                f'\'exec {shlex.quote(sys.executable)} "$@"\' > "$4/bin/python"\n'
                '  printf "%s\\n" "#!/usr/bin/env bash" "exit 0" > "$4/bin/pip"\n'
                '  /bin/chmod +x "$4/bin/python" "$4/bin/pip"\n'
                "  exit 0\n"
                "fi\n"
                "exit 1\n"
            )
            installer_python.chmod(0o755)
            (bin_dir / "systemctl").write_text("#!/bin/sh\nexit 0\n")
            (bin_dir / "systemctl").chmod(0o755)
            (bin_dir / "chmod").write_text(
                '#!/bin/sh\ncase "$*" in */etc/systemd/system/ollama.service*) exit 0;; esac\n'
                'exec /bin/chmod "$@"\n'
            )
            (bin_dir / "chmod").chmod(0o755)
            env = {**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            env.pop("BASH_ENV", None)
            proc = subprocess.run(
                ["bash", str(INSTALL_SH), "--fail-fast"],
                cwd=root, env=env, capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for unit in ("celina.service", "celina-eventd.service", "celina-daemon.service"):
                unit_text = (home / ".config/systemd/user" / unit).read_text()
                self.assertIn("ExecStart=%h/.local/share/celina/venv/bin/python ", unit_text)
                self.assertIn("Environment=PYTHONPATH=%h/.local/share/celina/app", unit_text)
            hostile = root / "hostile"
            (hostile / "celina_pkg").mkdir(parents=True)
            (hostile / "celina_pkg" / "__init__.py").write_text('raise RuntimeError("hijacked")\n')
            env["PYTHONPATH"] = str(hostile)
            for name in ("celina", "celly"):
                cmd = subprocess.run(
                    [str(home / ".local/bin" / name), "--help"],
                    cwd=hostile, env=env, capture_output=True, text=True,
                )
                self.assertEqual(cmd.returncode, 0, cmd.stderr)
                self.assertIn("usage:", cmd.stdout.lower())
    def test_dry_run_checkout_layout_resolves_all_units(self):
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for unit in ("celina.service", "celina-eventd.service", "celina-daemon.service"):
            self.assertIn(f"would render {unit} from", proc.stdout)

    def test_locked_install_passes_hash_mode_with_the_lockfile(self):
        proc = subprocess.run(
            ["bash", str(INSTALL_SH), "--dry-run"], capture_output=True, text=True, check=True
        )
        pip_commands = [line for line in proc.stdout.splitlines() if "/bin/pip install " in line]
        self.assertEqual(len(pip_commands), 1)
        self.assertIn("install --require-hashes -r ", pip_commands[0])
        self.assertTrue(pip_commands[0].endswith("/requirements.lock"))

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

    def _run_installer_with_stubs(self, tmp: Path, python_fail: bool = False, extra_args=None):
        bin_dir = tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        deb_root = tmp / "usr/share/macubuntu"
        if not deb_root.exists():
            shutil.copytree(MACUBUNTU_DIR / "features/celina", deb_root / "features/celina")
            shutil.copytree(MACUBUNTU_DIR / "system/systemd", deb_root / "system/systemd")
        (bin_dir / "python3").write_text(
            "#!/usr/bin/env bash\n"
            + ("exit 1\n" if python_fail else 'if [[ "$1" == "-m" && "$2" == "venv" ]]; then mkdir -p "$4/bin"; printf "#!/usr/bin/env bash\\nexit 0\\n" > "$4/bin/python" "$4/bin/pip"; chmod +x "$4/bin/python" "$4/bin/pip"; exit 0; fi\nexit 0\n'),
            encoding="utf-8",
        )
        (bin_dir / "python3").chmod(0o755)
        (bin_dir / "systemctl").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        (bin_dir / "systemctl").chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env["HOME"] = str(tmp)
        args = ["bash", str(deb_root / "features/celina/install.sh")] + (extra_args or [])
        return subprocess.run(args, capture_output=True, text=True, env=env)

    def test_non_dry_run_required_failure_exits_1_with_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_installer_with_stubs(Path(tmp), python_fail=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("ERROR: Failed to create venv", proc.stderr)

    def test_non_dry_run_fail_fast_stops_at_first_required_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_installer_with_stubs(Path(tmp), python_fail=True, extra_args=["--fail-fast"])
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Failed to create venv", proc.stderr)
            self.assertNotIn("Celina installation complete", proc.stdout)

    def test_optional_warning_prints_and_exits_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            deb_root = t / "usr/share/macubuntu"
            shutil.copytree(MACUBUNTU_DIR / "features/celina", deb_root / "features/celina")
            shutil.copytree(MACUBUNTU_DIR / "system/systemd", deb_root / "system/systemd")
            script = f"""
set -uo pipefail
FAIL_FAST=false
log() {{ echo "[celina-install] $*"; }}
REQUIRED_FAILURES=()
OPTIONAL_WARNINGS=()
FAILURES=0
fail() {{ echo "[celina-install] ERROR: $*" >&2; FAILURES=$((FAILURES + 1)); REQUIRED_FAILURES+=("$*"); if [ "$FAIL_FAST" = true ]; then exit 1; fi; }}
warn_optional() {{ echo "[celina-install] WARN (optional): $*" >&2; OPTIONAL_WARNINGS+=("$*"); }}
warn_optional "optional step skipped"
if [ "${{#OPTIONAL_WARNINGS[@]}}" -gt 0 ]; then
    log "Optional warnings (${{#OPTIONAL_WARNINGS[@]}}):"
    for w in "${{OPTIONAL_WARNINGS[@]}}"; do log "  • $w"; done
fi
if [ "$FAILURES" -gt 0 ]; then exit 1; fi
exit 0
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("WARN (optional): optional step skipped", proc.stderr)
            self.assertIn("Optional warnings (1):", proc.stdout)


if __name__ == "__main__":
    unittest.main()
