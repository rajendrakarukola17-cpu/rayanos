import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent


class TestStageFailureAndWarn(unittest.TestCase):
    def _make_stub_bin(self, tmp: Path, apt_exit: int = 100, pipx_exit: int = 0) -> Path:
        bin_dir = tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        stubs = {
            "sudo": '#!/usr/bin/env bash\n"$@"\n',
            "apt-get": f'#!/usr/bin/env bash\necho "apt-get $*" >> "{tmp}/apt.log"\nexit {apt_exit}\n',
            "dpkg": '#!/usr/bin/env bash\nexit 1\n',
            "apt-cache": '#!/usr/bin/env bash\nexit 0\n',
            "flatpak": '#!/usr/bin/env bash\nexit 1\n',
            "pipx": f'#!/usr/bin/env bash\nexit {pipx_exit}\n',
            "systemctl": '#!/usr/bin/env bash\nexit 0\n',
        }
        for name, body in stubs.items():
            p = bin_dir / name
            p.write_text(body, encoding="utf-8")
            p.chmod(0o755)
        return bin_dir

    def test_record_warn_writes_warn_file_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export WORKDIR="{t}"
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
record_warn "optional extra failed"
[[ -s "$WARN_FILE" ]] && grep -q "optional extra failed" "$WARN_FILE"
[[ ! -s "$FAILED_FILE" ]]
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("WARN: optional extra failed", proc.stdout)

    def test_stage34_failing_purge_records_fail_and_skips_ppa(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            bin_dir = self._make_stub_bin(t, apt_exit=100)
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
            env["HOME"] = str(t)
            env["WORKDIR"] = str(t)
            env["SNAPSHOT_ROOT"] = str(t / "snapshots")

            script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export ENABLE_SNAP_REMOVAL=true
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
write_root_file() {{ cat >/dev/null; }}
source "{MACUBUNTU_DIR}/stages/34-snap-removal.sh"
if [[ -s "$FAILED_FILE" ]]; then
    exit 1
fi
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 1)
            failed_text = (t / "failed.list").read_text(encoding="utf-8")
            self.assertIn("34-snap-removal: apt-get remove --purge snapd snap-store firefox failed", failed_text)
            self.assertIn("skipping Firefox PPA install because snap purge failed", failed_text)

    def test_stage45_enabled_vs_disabled_feature(self):
        for enabled, expect_rc, expect_apt in [("true", 1, True), ("false", 0, False)]:
            with self.subTest(enabled=enabled):
                with tempfile.TemporaryDirectory() as tmp:
                    t = Path(tmp)
                    bin_dir = self._make_stub_bin(t, apt_exit=100)
                    env = os.environ.copy()
                    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
                    env["HOME"] = str(t)
                    env["WORKDIR"] = str(t)
                    env["SNAPSHOT_ROOT"] = str(t / "snapshots")
                    script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
export ENABLE_KEEPASSXC={enabled}
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
if is_true "$ENABLE_KEEPASSXC"; then
    apt_install keepassxc || record_fail "45-apps-backups-search: apt_install keepassxc failed"
fi
[[ -s "$FAILED_FILE" ]] && exit 1
exit 0
"""
                    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
                    self.assertEqual(proc.returncode, expect_rc)
                    self.assertEqual((t / "apt.log").exists(), expect_apt)

    def test_stage10_optional_extra_failing_warns_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            bin_dir = self._make_stub_bin(t, apt_exit=0, pipx_exit=1)
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
            env["HOME"] = str(t)
            env["WORKDIR"] = str(t)
            script = f"""
set -uo pipefail
export REPO_DIR="{MACUBUNTU_DIR}"
export DRY_RUN=0
source "{MACUBUNTU_DIR}/core/common.sh"
init_runtime_state
run flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo || record_warn "10-base-deps: flatpak flathub remote-add failed"
[[ -s "$FAILED_FILE" ]] && exit 1
exit 0
"""
            proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("10-base-deps: flatpak flathub remote-add failed", (t / "warn.list").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
