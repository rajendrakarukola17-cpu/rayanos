"""Agent 5 audit fixes: D-01, D-02, D-06, H-01..H-03.

D-01 desktop DownloadManager: no SHA-256 / network-policy check; fsync per chunk.
D-02 WipeEngine used `pkexec rm -rf` directly on loosely validated paths.
D-06 uninstall.sh: wrong service names, /etc/macubuntu removed with rm -f,
     missing D-Bus session + polkit cleanup.
H-01..H-03 hardware-release-gate.sh: no llama-server / specialist-switch
     coverage, no RSS + swap logging.
"""

from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
import types
from pathlib import Path

import pytest

MACUBUNTU = Path(__file__).resolve().parent.parent
CENTER = MACUBUNTU / "apps" / "macubuntu-center"
UNINSTALL = MACUBUNTU / "uninstall.sh"
GATE = MACUBUNTU / "tools" / "hardware-release-gate.sh"


def _load_installer():
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a, **k: None
    repo = types.ModuleType("gi.repository")
    repo.Gio = types.SimpleNamespace()
    gi.repository = repo
    backend = types.ModuleType("backend")
    backend.STAGES_DIR = CENTER
    backend.write_root_file = lambda *a, **k: True
    # Stub gi/backend only for the load, then restore sys.modules:
    # leaking the fake gi breaks later tests that import the real one
    # (e.g. celina_pkg.dbus_service via test_mcp_perception_actuation).
    saved = {k: sys.modules.get(k) for k in ("gi", "gi.repository", "backend")}
    sys.modules.setdefault("gi", gi)
    sys.modules.setdefault("gi.repository", repo)
    sys.modules.setdefault("backend", backend)
    try:
        spec = importlib.util.spec_from_file_location("center_installer", CENTER / "installer.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["center_installer"] = mod
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod


installer = _load_installer()


class _Resp:
    def __init__(self, data: bytes):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, _n=-1):
        data, self._data = self._data, b""
        return data


# ---------------------------------------------------------------- D-01 -----


def test_download_refuses_unpinned_or_untrusted(tmp_path, monkeypatch):
    dm = installer.DownloadManager()
    dest = tmp_path / "base.tar.zst"
    monkeypatch.setattr(
        importlib.import_module("urllib.request"),
        "build_opener",
        lambda *h: types.SimpleNamespace(open=lambda *a, **k: _Resp(b"payload")),
    )
    # No SHA-256 pin: fail closed.
    assert dm.download_file("https://huggingface.co/x/base.tar.zst", dest) is False
    # Host outside the network-policy allowlist: fail closed.
    pin = hashlib.sha256(b"payload").hexdigest()
    assert (
        dm.download_file("https://evil.example.com/base.tar.zst", dest, expected_sha256=pin)
        is False
    )
    # Plain http: fail closed.
    assert dm.download_file("http://huggingface.co/x", dest, expected_sha256=pin) is False
    assert not dest.exists()


def test_download_sha_mismatch_deletes_part(tmp_path, monkeypatch):
    import urllib.request

    dm = installer.DownloadManager()
    dest = tmp_path / "base.tar.zst"
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *h: types.SimpleNamespace(open=lambda *a, **k: _Resp(b"payload")),
    )
    wrong = hashlib.sha256(b"other").hexdigest()
    assert (
        dm.download_file("https://huggingface.co/x/base.tar.zst", dest, expected_sha256=wrong)
        is False
    )
    assert not dest.exists()
    assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_download_success_fsyncs_once_not_per_chunk(tmp_path, monkeypatch):
    import urllib.request

    payload = b"chunk-data" * 5000
    dm = installer.DownloadManager()
    dest = tmp_path / "base.tar.zst"
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *h: types.SimpleNamespace(open=lambda *a, **k: _Resp(payload)),
    )
    fsyncs = []
    monkeypatch.setattr(installer.os, "fsync", lambda fd: fsyncs.append(fd))
    pin = hashlib.sha256(payload).hexdigest()
    assert (
        dm.download_file("https://huggingface.co/x/base.tar.zst", dest, expected_sha256=pin)
        is True
    )
    assert dest.read_bytes() == payload
    assert len(fsyncs) == 1, f"fsync must happen once at end, got {len(fsyncs)}"


# ---------------------------------------------------------------- D-02 -----


def test_wipe_helper_refuses_unscoped_system_paths(monkeypatch):
    wiper_cls = None
    for name in dir(installer):
        obj = getattr(installer, name)
        if isinstance(obj, type) and hasattr(obj, "_execute_wipe_target"):
            wiper_cls = obj
    assert wiper_cls is not None
    w = wiper_cls()
    calls = []
    monkeypatch.setattr(
        installer.subprocess,
        "run",
        lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(returncode=0),
    )
    for bad in ("/", "/etc", "/usr", "/usr/share", "/home", "/etc/passwd"):
        assert w._remove_system_path(Path(bad)) is False, bad
    assert calls == [], "refused paths must never reach pkexec"


def test_wipe_helper_allows_scoped_macubuntu_path(monkeypatch, tmp_path):
    wiper_cls = next(
        getattr(installer, n)
        for n in dir(installer)
        if isinstance(getattr(installer, n), type)
        and hasattr(getattr(installer, n), "_execute_wipe_target")
    )
    w = wiper_cls()
    calls = []
    monkeypatch.setattr(
        installer.subprocess,
        "run",
        lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(returncode=0),
    )
    assert w._remove_system_path(Path("/usr/share/themes/Macubuntu")) is True
    assert calls and calls[0][0] == "pkexec", calls
    assert any("macubuntu-remove-helper" in a for a in calls[0]), calls
    assert "rm" not in calls[0], calls
    # Symlinks are refused even under an allowed root.
    link = tmp_path / "link"
    link.symlink_to("/etc")
    assert w._validate_system_removal(link) is False


# ---------------------------------------------------------------- D-06 -----


def test_uninstall_script_service_names_and_cleanup():
    txt = UNINSTALL.read_text(encoding="utf-8")
    assert "ydotoold.service" in txt, "actual unit is ydotoold.service"
    assert "ydotool.service" not in txt.replace("ydotoold.service", "")
    assert "celina-approval-broker.service" in txt
    assert "celina-web-watch@" in txt
    assert "celina-ebpf-sensor.service" in txt, "shipped unit is celina-ebpf-sensor.service"
    assert "celina-ebpf-sense.service" not in txt.replace("celina-ebpf-sensor.service", "")
    assert "celina-npu@.service" in txt
    assert "macubuntu-ram-change.service" in txt
    # /etc/macubuntu is a directory: must not be in the rm -f list.
    rm_f_block = txt.split("for rf in")[1].split("done")[0]
    assert "/etc/macubuntu" not in rm_f_block
    assert 'rm -rf "/etc/macubuntu"' in txt or "rm -rf /etc/macubuntu" in txt
    # D-Bus session policy + activation, polkit action cleanup.
    for path in (
        "/etc/dbus-1/session.d/org.macubuntu.Celina.conf",
        "/etc/dbus-1/session.d/org.macubuntu.Celina.TierB.conf",
        "/usr/share/dbus-1/services/org.macubuntu.Celina.service",
        "/usr/share/polkit-1/actions/org.macubuntu.center.policy",
        "/usr/share/polkit-1/rules.d/99-scx-loader.rules",
    ):
        assert path in txt, f"uninstall.sh missing cleanup for {path}"
    # Privileged libexec helpers (updater + D-02 root removal helper):
    # binaries must not outlive the uninstall that removed their actions.
    for path in (
        "/usr/local/libexec/macubuntu-updater-helper",
        "/usr/local/libexec/macubuntu-remove-helper",
    ):
        assert path in txt, f"uninstall.sh missing cleanup for {path}"


# ------------------------------------------------------------- H-01..03 ----


def test_hardware_gate_covers_llama_specialist_with_rss_swap():
    txt = GATE.read_text(encoding="utf-8")
    assert "llama-switch" in txt
    assert "llama-server" in txt
    assert "VmRSS" in txt or "RSS" in txt
    assert "Swap" in txt
    r = subprocess.run(
        ["bash", str(GATE), "--dry-run", "--test", "llama-switch"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    out = r.stdout.lower()
    assert "llama-server" in out and "specialist" in out
    assert "rss" in out and "swap" in out


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
