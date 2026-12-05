"""D-03: the llama-server endpoint must be resolvable, and absence must be clean.

`_llama_uds_client()` used `base_url="http://llama.local"`. With a UDS
transport that value is never consulted, so it looked harmless -- but it reads
like a real endpoint, and the moment the transport is dropped or a TCP fallback
is introduced the failure is a DNS error naming a host that has never existed.

It is now `http://127.0.0.1`: correct if consulted, inert if not. The socket
path comes from one function so the client and its callers cannot drift.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

APP_ROOT = Path(__file__).resolve().parents[1] / "apps" / "macubuntu-center"


def _install_gi_stub() -> None:
    """Provide just enough `gi` for backend.py to import.

    backend.py touches exactly two things from GObject introspection:
    `gi.require_version(name, ver)` and `from gi.repository import GLib,
    Secret`. Stubbing those keeps these tests *running* on a box without
    PyGObject -- which matters, because a skipped test proves nothing about
    the endpoint, and the real endpoint logic under test has nothing to do
    with GObject.
    """
    if "gi" in sys.modules:
        return

    class _Anything:
        """Accepts any attribute access, call, or subscription."""

        def __getattr__(self, _name):
            return _Anything()

        def __call__(self, *_a, **_k):
            return _Anything()

        def __getitem__(self, _k):
            return _Anything()

    gi_mod = types.ModuleType("gi")
    gi_mod.require_version = lambda *_a, **_k: None
    repo = types.ModuleType("gi.repository")
    repo.GLib = _Anything()
    repo.Secret = _Anything()
    repo.Gtk = _Anything()
    repo.Adw = _Anything()
    gi_mod.repository = repo
    sys.modules["gi"] = gi_mod
    sys.modules["gi.repository"] = repo


@pytest.fixture()
def backend(monkeypatch):
    """Import backend.py without needing a display, a session bus or secrets."""
    _install_gi_stub()
    monkeypatch.setattr(sys, "path", [str(APP_ROOT), *sys.path])
    pytest.importorskip("httpx", reason="backend.py uses httpx for the UDS transport")
    import backend as mod

    return mod


class TestNoUnresolvableHost:
    def test_base_url_is_a_loopback_literal(self, backend, tmp_path, monkeypatch):
        sock = tmp_path / "llama.sock"
        sock.write_text("")
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(sock))

        client = backend._llama_uds_client()
        assert client is not None
        try:
            assert client.base_url.host == "127.0.0.1", (
                f"endpoint host is {client.base_url.host!r}; a made-up hostname "
                "turns a transport regression into a DNS error"
            )
            assert "llama.local" not in str(client.base_url)
        finally:
            client.close()

    def test_the_source_contains_no_llama_local(self):
        src = (APP_ROOT / "backend.py").read_text(encoding="utf-8")
        assert "llama.local" not in src, (
            "the placeholder host is back; it is not resolvable and must not "
            "be used as a stand-in endpoint"
        )


class TestMissingSocketFailsCleanly:
    def test_absent_socket_returns_none_rather_than_raising(self, backend, tmp_path, monkeypatch):
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(tmp_path / "nothing-here.sock"))
        assert backend._llama_uds_client() is None

    def test_absent_socket_reports_no_models(self, backend, tmp_path, monkeypatch):
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(tmp_path / "nothing-here.sock"))
        assert backend.get_loaded_llama_models() == []

    def test_absent_socket_unloads_nothing(self, backend, tmp_path, monkeypatch):
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(tmp_path / "nothing-here.sock"))
        assert backend.unload_all_llama_models() == 0

    def test_unreachable_socket_is_not_an_exception(self, backend, tmp_path, monkeypatch):
        """A socket file that no server is listening on must not escape."""
        stale = tmp_path / "stale.sock"
        stale.write_text("")
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(stale))

        client = backend._llama_uds_client()
        assert client is not None, "a socket file that exists is worth trying"
        client.close()
        assert backend.get_loaded_llama_models() == [], (
            "a connection failure must read as 'nothing loaded', not raise"
        )


class TestSocketPathResolution:
    def test_override_wins(self, backend, monkeypatch, tmp_path):
        custom = tmp_path / "custom.sock"
        monkeypatch.setenv("CELINA_LLAMA_SOCK", str(custom))
        assert backend._llama_socket_path() == custom

    def test_xdg_runtime_dir_is_honoured(self, backend, monkeypatch):
        monkeypatch.delenv("CELINA_LLAMA_SOCK", raising=False)
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/4242")
        assert backend._llama_socket_path() == Path("/run/user/4242/celina/llama.sock")

    def test_falls_back_to_uid(self, backend, monkeypatch):
        monkeypatch.delenv("CELINA_LLAMA_SOCK", raising=False)
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        import os as _os

        assert backend._llama_socket_path() == Path(f"/run/user/{_os.getuid()}/celina/llama.sock")
