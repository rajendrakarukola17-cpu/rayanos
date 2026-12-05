"""D-02 completion: root removal helper validates on the root side.

The pre-existing flow validated the path unprivileged and then ran
``pkexec rm -rf`` — a swap between check and removal (or a symlinked
parent) could redirect the root deletion. These tests pin the fix:

* the helper itself (running as root via a polkit-bound action)
  re-validates, resolving against swaps and symlinked parents;
* only the listed roots may be removed;
* the GUI never falls back to direct execution for system removals.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

MACUBUNTU = Path(__file__).resolve().parent.parent
CENTER = MACUBUNTU / "apps" / "macubuntu-center"
HELPER = MACUBUNTU / "libexec" / "macubuntu-remove-helper"
POLICY = MACUBUNTU / "polkit" / "org.macubuntu.center.policy"


def _load_helper():
    loader = importlib.machinery.SourceFileLoader("macubuntu_remove_helper", str(HELPER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _load_installer():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a, **k: None
    repo = types.ModuleType("gi.repository")
    repo.Gio = types.SimpleNamespace()
    gi.repository = repo
    backend = types.ModuleType("backend")
    backend.STAGES_DIR = CENTER
    backend.write_root_file = lambda *a, **k: True
    saved = {k: sys.modules.get(k) for k in ("gi", "gi.repository", "backend")}
    sys.modules.setdefault("gi", gi)
    sys.modules.setdefault("gi.repository", repo)
    sys.modules.setdefault("backend", backend)
    try:
        spec = importlib.util.spec_from_file_location("center_installer", CENTER / "installer.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod


@pytest.fixture()
def roots(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    return (str(allowed),)


def test_path_outside_roots_is_refused(roots, tmp_path):
    h = _load_helper()
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "keep.txt"
    victim.write_text("keep")
    with pytest.raises(h.RemovalRefused):
        h.safe_remove(str(victim), roots=roots)
    assert victim.read_text() == "keep"


def test_symlinked_parent_is_refused(roots, tmp_path):
    h = _load_helper()
    allowed = Path(roots[0])
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("keep")
    (allowed / "linkdir").symlink_to(outside, target_is_directory=True)
    with pytest.raises(h.RemovalRefused):
        h.safe_remove(str(allowed / "linkdir" / "victim.txt"), roots=roots)
    assert victim.read_text() == "keep"


def test_swap_after_check_is_refused(roots, tmp_path):
    """Validate, then swap a parent for a symlink: removal must refuse."""
    h = _load_helper()
    allowed = Path(roots[0])
    real = allowed / "sub"
    real.mkdir()
    target = real / "data.txt"
    target.write_text("scoped")
    # The unprivileged-side check passes at this point in time.
    resolved, _root = h.resolve_allowed(str(target), roots=roots)
    assert resolved == Path(os.path.realpath(target))
    # Attacker swaps the checked directory for a symlink to outside.
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "data.txt"
    victim.write_text("keep")
    real.rename(allowed / "sub-real")
    (allowed / "sub").symlink_to(outside, target_is_directory=True)
    with pytest.raises(h.RemovalRefused):
        h.safe_remove(str(target), roots=roots)
    assert victim.read_text() == "keep"
    assert (allowed / "sub-real" / "data.txt").read_text() == "scoped"


def test_scoped_removal_works(roots, tmp_path):
    h = _load_helper()
    allowed = Path(roots[0])
    tree = allowed / "tree"
    (tree / "nested").mkdir(parents=True)
    (tree / "nested" / "f.txt").write_text("x")
    h.safe_remove(str(tree), roots=roots)
    assert not tree.exists()
    single = allowed / "one.txt"
    single.write_text("x")
    h.safe_remove(str(single), roots=roots)
    assert not single.exists()


def test_helper_cli_refuses_and_removes(roots, tmp_path, monkeypatch):
    monkeypatch.setenv("MACUBUNTU_REMOVE_HELPER_TEST", "1")
    allowed = Path(roots[0])
    f = allowed / "cli.txt"
    f.write_text("x")
    ok = subprocess.run(
        [sys.executable, str(HELPER), "--roots", roots[0], str(f)],
        capture_output=True, text=True, timeout=30,
    )
    assert ok.returncode == 0, ok.stderr
    assert not f.exists()
    bad = subprocess.run(
        [sys.executable, str(HELPER), "--roots", roots[0], "/etc/passwd"],
        capture_output=True, text=True, timeout=30,
    )
    assert bad.returncode == 2
    assert Path("/etc/passwd").exists()


def test_polkit_action_binds_helper():
    txt = POLICY.read_text(encoding="utf-8")
    assert "org.macubuntu.center.remove" in txt
    assert "/usr/local/libexec/macubuntu-remove-helper" in txt
    assert "auth_admin" in txt


def test_installer_uses_helper_without_direct_fallback(monkeypatch):
    installer = _load_installer()
    wiper_cls = next(
        getattr(installer, n)
        for n in dir(installer)
        if isinstance(getattr(installer, n), type)
        and hasattr(getattr(installer, n), "_execute_wipe_target")
    )
    w = wiper_cls()
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    assert w._remove_system_path(Path("/usr/share/themes/Macubuntu")) is True
    assert calls, "helper must be invoked"
    flat = [a for cmd in calls for a in cmd]
    assert "pkexec" in flat
    assert any("macubuntu-remove-helper" in a for a in flat), calls
    assert "rm" not in flat, f"direct rm must never be executed: {calls}"

    # pkexec missing -> refusal, never a direct-execution fallback.
    def missing(cmd, **kw):
        calls.append(cmd)
        raise FileNotFoundError("pkexec")

    monkeypatch.setattr(installer.subprocess, "run", missing)
    calls.clear()
    assert w._remove_system_path(Path("/usr/share/themes/Macubuntu")) is False
    assert all(cmd[0] == "pkexec" for cmd in calls), calls
