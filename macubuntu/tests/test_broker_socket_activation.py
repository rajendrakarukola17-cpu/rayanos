"""D6/W0-03: broker socket activation fd adoption.

The daemon must adopt systemd-passed listening fds (LISTEN_FDS, in
ListenStream order) when present and keep its direct-bind behaviour
otherwise. Real systemd user-session activation remains NOT VERIFIED
(needs a live host, G4); this exercises the fd mechanics only.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path


MACUBUNTU = Path(__file__).resolve().parent.parent


def _load():
    import importlib

    return importlib.import_module("celina_pkg.approval_broker_daemon")


def test_listen_fds_parsing():
    m = _load()
    assert m._systemd_listen_fds({}) == 0
    assert m._systemd_listen_fds({"LISTEN_FDS": "2"}) == 2
    assert m._systemd_listen_fds({"LISTEN_FDS": "junk"}) == 0
    assert m._systemd_listen_fds({"LISTEN_FDS": "-1"}) == 0


def test_adopts_systemd_fd_instead_of_binding(tmp_path, monkeypatch):
    m = _load()
    path = tmp_path / "cmd.sock"
    real = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    real.bind(str(path))
    real.listen(4)
    # Hand the listening socket over as fd 3, as systemd would.
    saved = None
    try:
        saved = os.dup(3)
    except OSError:
        pass
    os.dup2(real.fileno(), 3)
    monkeypatch.setenv("LISTEN_FDS", "1")
    try:
        adopted = m._bind_private_socket(str(path), systemd_fd_index=0)
        try:
            assert adopted.fileno() == 3
            assert adopted.getsockname() == str(path)
        finally:
            adopted.close()
    finally:
        if saved is not None:
            os.dup2(saved, 3)
            os.close(saved)
        real.close()


def test_direct_bind_unchanged_without_systemd_fds(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.delenv("LISTEN_FDS", raising=False)
    path = tmp_path / "ui.sock"
    listener = m._bind_private_socket(str(path), systemd_fd_index=1)
    try:
        assert path.exists()
        assert oct(path.stat().st_mode & 0o777) == "0o600"
    finally:
        listener.close()


def test_socket_unit_matches_service_paths_and_order():
    units = MACUBUNTU / "system" / "systemd"
    sock = (units / "celina-approval-broker.socket").read_text(encoding="utf-8")
    svc = (units / "celina-approval-broker.service").read_text(encoding="utf-8")
    streams = [ln for ln in sock.splitlines() if ln.startswith("ListenStream=")]
    assert len(streams) == 2
    assert streams[0].endswith("approval-broker-cmd.sock")  # command first
    assert streams[1].endswith("approval-broker-ui.sock")  # ui second
    assert "SocketMode=0600" in sock
    assert "approval-broker-cmd.sock" in svc and "approval-broker-ui.sock" in svc
    # Default-off posture retained: no real [Install] section (the word
    # appears only in the header comment explaining its absence).
    non_comment = [ln for ln in svc.splitlines() if not ln.lstrip().startswith("#")]
    assert "[Install]" not in non_comment


def test_trusted_issuer_stays_fail_closed():
    """W0-03: _trusted_issuer_available() must remain False until G4."""
    approval = (MACUBUNTU / "features" / "celina" / "celina_pkg" / "approval.py").read_text(
        encoding="utf-8"
    )
    body = approval.split("def _trusted_issuer_available()", 1)[1].split("\ndef ", 1)[0]
    assert "return False" in body, body
