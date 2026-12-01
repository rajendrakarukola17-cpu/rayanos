"""Relocation checks use no desktop, network, installed service, or real data."""
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "features/celina/celina_pkg"


def test_tools_live_only_in_canonical_package():
    for name in ("visual_intelligence", "web_watch"):
        module = importlib.import_module(f"celina_pkg.tools.{name}")
        assert Path(module.__file__).resolve() == (PKG / "tools" / f"{name}.py").resolve()
        assert not (ROOT / "celina/tools" / f"{name}.py").exists()
    assert not (ROOT / "celina").exists()


def test_web_watch_service_targets_source_module_path():
    service = (ROOT / "system/systemd/celina-web-watch@.service").read_text()
    assert (
        "ExecStart=/home/%i/.local/share/celina/venv/bin/python3 "
        "-m celina_pkg.tools.web_watch --run-once"
    ) in service
    assert "Environment=PYTHONPATH=/home/%i/.local/share/celina/app" in service
    assert (
        "Documentation=file:///home/%i/.local/share/celina/app/celina_pkg/tools/web_watch.py"
        in service
    )


def test_web_watch_help_as_direct_script_and_installed_module(tmp_path):
    # Copy the same package/hardware trees as the installer; never touch its real app dir.
    app = tmp_path / "app"
    app.mkdir()
    shutil.copytree(PKG, app / "celina_pkg", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "features/celina/celina_hardware", app / "celina_hardware", ignore=shutil.ignore_patterns("__pycache__"))
    env = os.environ.copy()
    env.update(HOME=str(tmp_path), PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1")
    for command, cwd in (
        ([sys.executable, str(PKG / "tools/web_watch.py"), "--help"], tmp_path),
        ([sys.executable, str(app / "celina_pkg/tools/web_watch.py"), "--help"], tmp_path),
        ([sys.executable, "-m", "celina_pkg.tools.web_watch", "--help"], app),
    ):
        result = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert "--run-once" in result.stdout

    # The service argument must also work against an empty, disposable HOME.
    result = subprocess.run(
        [sys.executable, str(PKG / "tools/web_watch.py"), "--run-once"],
        cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "No watched URLs" in result.stdout
    assert not (tmp_path / ".local/share/celina/web_watch").exists()
