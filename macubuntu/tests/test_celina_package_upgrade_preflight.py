"""Installer preflight tests with disposable HOME; never install or start services."""
import os
from pathlib import Path
import subprocess

import pytest

INSTALLER = Path(__file__).resolve().parents[1] / "features/celina/install.sh"


@pytest.mark.parametrize("kind", ["file", "dangling-symlink", "directory"])
def test_legacy_dispatcher_conflict_stops_dry_run_before_install_steps(tmp_path, kind):
    home = tmp_path / "home"
    legacy = home / ".local/share/celina/app/celina_pkg/tools.py"
    legacy.parent.mkdir(parents=True)
    if kind == "file":
        legacy.write_text("# preserve legacy content\n", encoding="utf-8")
    elif kind == "dangling-symlink":
        legacy.symlink_to("missing-user-file")
    else:
        legacy.mkdir()
        (legacy / "keep").write_text("keep", encoding="utf-8")
    env = {**os.environ, "HOME": str(home), "DRY_RUN": "true"}
    result = subprocess.run(["bash", str(INSTALLER), "--dry-run"], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "legacy" in result.stderr.lower() and "tools.py" in result.stderr
    assert "Creating Python venv" not in result.stdout
    assert not (home / ".local/share/celina/venv").exists()
    if kind == "file":
        assert legacy.read_text(encoding="utf-8") == "# preserve legacy content\n"
    elif kind == "dangling-symlink":
        assert legacy.is_symlink() and os.readlink(legacy) == "missing-user-file"
    else:
        assert (legacy / "keep").read_text(encoding="utf-8") == "keep"


def test_fresh_install_dry_run_does_not_hit_legacy_preflight(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "DRY_RUN": "true"}
    result = subprocess.run(["bash", str(INSTALLER), "--dry-run"], env=env,
                            capture_output=True, text=True, timeout=20)
    assert "Creating Python venv" in result.stdout
    assert "legacy tools.py" not in result.stderr.lower()
    assert not (home / ".local/share/celina/venv").exists()


def test_actual_mode_also_fails_before_external_install_commands(tmp_path):
    home = tmp_path / "home"
    legacy = home / ".local/share/celina/app/celina_pkg/tools.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("do not remove\n", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "executed"
    # Even if a regression bypasses the guard, these stand-ins prevent host
    # install commands and service calls. dirname is needed to locate the script.
    for name in ("python3", "mkdir", "cp", "chmod", "tee", "sed", "ln", "install", "systemctl"):
        command = fake_bin / name
        command.write_text(f"#!/bin/sh\nprintf '%s\\n' {name} >> '{marker}'\nexit 99\n", encoding="utf-8")
        command.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "DRY_RUN": "false", "PATH": f"{fake_bin}:/usr/bin:/bin"}
    result = subprocess.run(["/bin/bash", str(INSTALLER)], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    assert "legacy" in result.stderr.lower() and "tools.py" in result.stderr
    assert not marker.exists()
    assert legacy.read_text(encoding="utf-8") == "do not remove\n"


def test_stage_70_stops_at_upgrade_preflight_before_planned_side_effects(tmp_path):
    root = INSTALLER.parents[2]
    home = tmp_path / "home"
    legacy = home / ".local/share/celina/app/celina_pkg/tools.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("preserve\n", encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
           "REPO_DIR": str(root), "DRY_RUN": "1", "ENABLE_CELINA": "true"}
    result = subprocess.run(["bash", str(root / "stages/70-feature-celina.sh")], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert "legacy" in result.stderr.lower() and "tools.py" in result.stderr
    assert "would write ~/.config/systemd" not in result.stdout
    assert "ollama pull" not in result.stdout
    assert not (home / ".config").exists()
    assert legacy.read_text(encoding="utf-8") == "preserve\n"


def test_stage_70_disabled_ignores_legacy_module(tmp_path):
    root = INSTALLER.parents[2]
    home = tmp_path / "home"
    legacy = home / ".local/share/celina/app/celina_pkg/tools.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("preserve\n", encoding="utf-8")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
           "REPO_DIR": str(root), "DRY_RUN": "1", "ENABLE_CELINA": "false"}
    result = subprocess.run(["bash", str(root / "stages/70-feature-celina.sh")], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Skipping" in result.stdout
    assert legacy.read_text(encoding="utf-8") == "preserve\n"


def test_stage_70_actual_mode_conflict_stops_before_runtime_or_external_actions(tmp_path):
    root = INSTALLER.parents[2]
    home = tmp_path / "home"
    legacy = home / ".local/share/celina/app/celina_pkg/tools.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("preserve\n", encoding="utf-8")
    work = tmp_path / "runtime"
    work.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "executed"
    for name in ("ollama", "systemctl", "sudo", "python3", "pip", "mkdir", "chmod", "cp", "install"):
        command = fake_bin / name
        command.write_text(f"#!/bin/sh\nprintf '%s\\n' {name} >> '{marker}'\nexit 99\n", encoding="utf-8")
        command.chmod(0o755)
    env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "HOME": str(home), "REPO_DIR": str(root),
           "DRY_RUN": "0", "ENABLE_CELINA": "true", "WORKDIR": str(work)}
    result = subprocess.run(["/bin/bash", str(root / "stages/70-feature-celina.sh")], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert "legacy" in result.stderr.lower() and "tools.py" in result.stderr
    assert not marker.exists()
    assert not list(work.iterdir())
    assert not (home / ".config").exists()
    assert legacy.read_text(encoding="utf-8") == "preserve\n"


def test_check_upgrade_only_is_read_only_with_fresh_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "DRY_RUN": "false"}
    result = subprocess.run(["/bin/bash", str(INSTALLER), "--check-upgrade"], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert not list(home.iterdir())
    assert "Creating Python venv" not in result.stdout


def test_stage_70_fresh_dry_run_reaches_normal_preview(tmp_path):
    root = INSTALLER.parents[2]
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
           "REPO_DIR": str(root), "DRY_RUN": "1", "ENABLE_CELINA": "true"}
    result = subprocess.run(["bash", str(root / "stages/70-feature-celina.sh")], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "would write ~/.config/systemd" in result.stdout
    assert "[dry-run]" in result.stdout
    assert not (home / ".local/share/celina/venv").exists()
