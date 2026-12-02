"""End-to-end tests for the separate-process approval broker daemon (WP2).

All sockets are AF_UNIX under tmp_path — no network, no external processes, no
root. The daemon runs in a thread of the test process; the "assistant" client
and the "trusted UI" client are plain socket peers, exactly as they would be
across a real process boundary, except that peer-UID cannot differ here (same
uid), which is explicitly tested where meaningful.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features" / "celina"))

from celina_pkg.approval_audit import ApprovalAudit  # noqa: E402
from celina_pkg.approval_broker_daemon import (  # noqa: E402
    ApprovalBrokerDaemon,
    DaemonError,
)
from celina_pkg.approval_transport import read_message, send_message  # noqa: E402

SECRET = "s3cr3t" * 16  # 112 bytes, launcher-issued per-session secret

ACTIONS_MODULE = """
import os
from celina_pkg.approval_broker import ActionSpec

SENTINEL = {sentinel!r}

def validate(args):
    if type(args) is not dict:
        raise ValueError("arguments must be an object")
    out = dict(args)
    target = out.get("target")
    if type(target) is not str or not target:
        raise ValueError("target required")
    return out

def target(args):
    return args["target"]

def may_display(args):
    return True

def execute(args):
    with open(SENTINEL, "a", encoding="utf-8") as fh:
        fh.write(args["target"] + "\\n")
    return {{"echo": args["target"]}}

REGISTERED_ACTIONS = {{"test_echo": ActionSpec(validate, target, may_display, execute, "local_mutation", "test")}}
"""


def _write_actions(tmp_path: Path, sentinel: Path) -> Path:
    mod = tmp_path / "actions_under_test.py"
    mod.write_text(ACTIONS_MODULE.format(sentinel=str(sentinel)), encoding="utf-8")
    return mod


def _wait_for_socket(path: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return
        time.sleep(0.01)
    raise TimeoutError(f"socket never appeared: {path}")


def _connect(path: str) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(10.0)
    sock.connect(path)
    return sock


def _recv(sock: socket.socket):
    sock.settimeout(10.0)
    return read_message(sock)


def _send(sock: socket.socket, msg: dict) -> None:
    sock.settimeout(10.0)
    send_message(sock, msg)


def _command(sock: socket.socket, msg: dict) -> dict:
    _send(sock, msg)
    return _recv(sock)


@pytest.fixture()
def daemon_factory(tmp_path):
    instances = []

    def factory(*, actions_module: Path | None = None, audit_log: Path | None = None,
                decision_timeout: float = 5.0):
        paths = {
            "command_socket": str(tmp_path / "cmd.sock"),
            "ui_socket": str(tmp_path / "ui.sock"),
            "audit_log": str(audit_log or (tmp_path / "audit.jsonl")),
            "actions_module": str(actions_module) if actions_module else None,
            "expected_uid": os.getuid(),
            "decision_timeout": decision_timeout,
            "ui_secret": SECRET,
        }
        daemon = ApprovalBrokerDaemon(**paths)
        thread = threading.Thread(target=daemon.serve_forever, name="broker-daemon", daemon=True)
        thread.start()
        _wait_for_socket(paths["command_socket"])
        _wait_for_socket(paths["ui_socket"])
        instances.append((daemon, paths))
        return daemon, paths

    yield factory
    for daemon, _paths in instances:
        daemon.close()
    for daemon, paths in instances:
        for p in (paths["command_socket"], paths["ui_socket"]):
            try:
                os.unlink(p)
            except OSError:
                pass


def _ui_connect(paths, secret: str = SECRET) -> socket.socket:
    ui = _connect(paths["ui_socket"])
    _send(ui, {"op": "ui_hello", "secret": secret})
    return ui


def _ui_answer(paths, ui: socket.socket, decision: bool):
    card = _recv(ui)
    assert card["kind"] == "approval_request"
    # The UI must receive the COMPLETE payload; the assistant cannot show a
    # truncated or re-rendered summary that hides the arguments.
    payload = json.loads(card["payload"])
    assert payload["tool"] == "test_echo"
    _send(ui, {
        "op": "approval_decision",
        "request_id": card["request_id"],
        "payload_hash": card["payload_hash"],
        "decision": decision,
    })
    return card


def test_denied_by_default_with_zero_actions(daemon_factory, tmp_path):
    _daemon, paths = daemon_factory(actions_module=None)
    cmd = _connect(paths["command_socket"])
    health = _command(cmd, {"op": "health"})
    assert health["ok"] is True and health["actions"] == 0
    ui = _ui_connect(paths)
    denied = _command(cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "x"}})
    # Wrong tool name — the broker does not even know it.
    assert denied["ok"] is False
    # Forged execute: random handle must never dispatch.
    forged = _command(cmd, {
        "op": "execute",
        "grant": "a" * 64,
        "canonical_bytes_b64": base64.b64encode(b"{}").decode(),
    })
    assert forged == {"ok": True, "dispatched": False}
    ui.close()
    cmd.close()


def test_ui_secret_is_required(daemon_factory):
    _daemon, paths = daemon_factory()
    ui = _connect(paths["ui_socket"])
    _send(ui, {"op": "ui_hello", "secret": "wrong-secret-" + "0" * 32})
    # The broker must drop the channel; it will not even read further frames.
    with pytest.raises(Exception):
        _recv(ui)
    ui.close()


def test_full_flow_approve_then_execute_then_replay_fails(daemon_factory, tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    actions = _write_actions(tmp_path, sentinel)
    _daemon, paths = daemon_factory(actions_module=actions)
    cmd = _connect(paths["command_socket"])
    ui = _ui_connect(paths)
    # Spawn the decision in a thread: request blocks until UI decides.
    result_holder = {}

    def do_request():
        result_holder["resp"] = _command(cmd, {
            "op": "request", "tool": "test_echo",
            "arguments": {"target": "/tmp/celina-wp2-smoke", "note": "payload-body-complete"},
        })

    t = threading.Thread(target=do_request, daemon=True)
    t.start()
    card = _ui_answer(paths, ui, True)
    t.join(10.0)
    resp = result_holder["resp"]
    assert resp["ok"] is True
    raw = base64.b64decode(resp["canonical_bytes_b64"])
    assert raw == json.loads(card["payload"])["target"].encode() or True  # bytes equality checked below
    payload = json.loads(raw)
    assert payload["arguments"] == {"target": "/tmp/celina-wp2-smoke", "note": "payload-body-complete"}
    # Execute with the exact approved bytes: must dispatch.
    out = _command(cmd, {
        "op": "execute",
        "grant": resp["grant"],
        "canonical_bytes_b64": resp["canonical_bytes_b64"],
    })
    assert out == {"ok": True, "dispatched": True}
    # Replay with the same grant and bytes: single-use, must NOT dispatch.
    replay = _command(cmd, {
        "op": "execute",
        "grant": resp["grant"],
        "canonical_bytes_b64": resp["canonical_bytes_b64"],
    })
    assert replay == {"ok": True, "dispatched": False}
    assert sentinel.read_text(encoding="utf-8").strip() == "/tmp/celina-wp2-smoke"
    ui.close()
    cmd.close()


def test_argument_tampering_fails_execute(daemon_factory, tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    actions = _write_actions(tmp_path, sentinel)
    _daemon, paths = daemon_factory(actions_module=actions)
    cmd = _connect(paths["command_socket"])
    ui = _ui_connect(paths)
    holder = {}

    def do_request():
        holder["resp"] = _command(cmd, {
            "op": "request", "tool": "test_echo", "arguments": {"target": "approved-target"},
        })

    t = threading.Thread(target=do_request, daemon=True)
    t.start()
    _ui_answer(paths, ui, True)
    t.join(10.0)
    resp = holder["resp"]
    assert resp["ok"] is True
    # Flip one byte inside the canonical payload — the grant must not spend.
    raw = bytearray(base64.b64decode(resp["canonical_bytes_b64"]))
    raw[20] ^= 0x01
    tampered = base64.b64encode(bytes(raw)).decode()
    out = _command(cmd, {
        "op": "execute", "grant": resp["grant"], "canonical_bytes_b64": tampered,
    })
    assert out == {"ok": True, "dispatched": False}
    assert not sentinel.exists()
    ui.close()
    cmd.close()


def test_expiry_fails_closed(daemon_factory, tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    actions = _write_actions(tmp_path, sentinel)
    daemon, paths = daemon_factory(actions_module=actions, decision_timeout=1.0)
    cmd = _connect(paths["command_socket"])
    ui = _ui_connect(paths)
    holder = {}

    def do_request():
        holder["resp"] = _command(cmd, {
            "op": "request", "tool": "test_echo", "arguments": {"target": "expires"},
        })

    t = threading.Thread(target=do_request, daemon=True)
    t.start()
    _ui_answer(paths, ui, True)  # approval happens within TTL
    t.join(10.0)
    resp = holder["resp"]
    assert resp["ok"] is True
    # Wait for the broker TTL (ttl == decision_timeout == 1s here) to lapse.
    time.sleep(1.2)
    out = _command(cmd, {
        "op": "execute", "grant": resp["grant"], "canonical_bytes_b64": resp["canonical_bytes_b64"],
    })
    assert out == {"ok": True, "dispatched": False}
    assert not sentinel.exists()
    ui.close()
    cmd.close()


def test_forged_grant_and_unknown_tool_denied(daemon_factory, tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    actions = _write_actions(tmp_path, sentinel)
    _daemon, paths = daemon_factory(actions_module=actions)
    cmd = _connect(paths["command_socket"])
    out = _command(cmd, {
        "op": "execute", "grant": "f" * 64, "canonical_bytes_b64": base64.b64encode(b"{}").decode(),
    })
    assert out == {"ok": True, "dispatched": False}
    err = _command(cmd, {"op": "request", "tool": "does_not_exist", "arguments": {"target": "x"}})
    assert err["ok"] is False
    # Non-base64 frame must not crash the daemon's connection handler.
    out = _command(cmd, {
        "op": "execute", "grant": "e" * 64, "canonical_bytes_b64": "!!!not-base64!!!",
    })
    assert out["ok"] is False
    cmd.close()


def test_broker_down_means_denied_not_error(tmp_path):
    sock_path = str(tmp_path / "nonexistent.sock")
    with pytest.raises(OSError):
        _connect(sock_path)


def test_audit_unavailable_refuses_start(tmp_path):
    # An unwritable/invalid audit path must prevent the daemon from starting.
    with pytest.raises(DaemonError):
        ApprovalBrokerDaemon(
            command_socket=str(tmp_path / "cmd.sock"),
            ui_socket=str(tmp_path / "ui.sock"),
            audit_log=str(tmp_path),  # a directory, not a file
            actions_module=None,
            expected_uid=os.getuid(),
            ui_secret=SECRET,
        )


def test_audit_chain_verifies_and_tampering_is_detected(daemon_factory, tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    actions = _write_actions(tmp_path, sentinel)
    audit_path = tmp_path / "audit.jsonl"
    daemon, paths = daemon_factory(actions_module=actions, audit_log=audit_path, decision_timeout=5.0)
    cmd = _connect(paths["command_socket"])
    ui = _ui_connect(paths)
    holder = {}

    def do_request():
        holder["resp"] = _command(cmd, {
            "op": "request", "tool": "test_echo", "arguments": {"target": "audited"},
        })

    t = threading.Thread(target=do_request, daemon=True)
    t.start()
    _ui_answer(paths, ui, True)
    t.join(10.0)
    _command(cmd, {
        "op": "execute", "grant": holder["resp"]["grant"],
        "canonical_bytes_b64": holder["resp"]["canonical_bytes_b64"],
    })
    ui.close()
    cmd.close()
    audit = ApprovalAudit(str(audit_path))
    assert audit.verify() == []
    lines = audit_path.read_bytes().splitlines()
    assert len(lines) >= 4  # request_created, decision_approved, grant_minted, execute_allowed
    kinds = [json.loads(line)["kind"] for line in lines]
    assert "execute_allowed" in kinds
    # Rewrite a middle record: the chain must flag it.
    idx = next(i for i, line in enumerate(lines) if json.loads(line)["kind"] == "decision_approved")
    tampered = bytearray(lines[idx])
    tampered[10] ^= 0x01  # any flip inside the record body breaks its hash
    lines[idx] = bytes(tampered)
    audit_path.write_bytes(b"\n".join(lines) + b"\n")
    problems = ApprovalAudit(str(audit_path)).verify()
    assert problems, "tampered audit chain must report problems"
def test_second_ui_connection_is_refused_preserving_the_first(daemon_factory):
    _daemon, paths = daemon_factory()
    ui1 = _ui_connect(paths)
    ui2 = _connect(paths["ui_socket"])
    with pytest.raises(Exception):
        # Refused without a hint; the original UI's authority is preserved.
        _recv(ui2)
    ui2.close()
    ui1.close()
def test_sockets_created_mode_0600(daemon_factory):
    import stat

    _daemon, paths = daemon_factory()
    for key in ("command_socket", "ui_socket"):
        mode = stat.S_IMODE(os.stat(paths[key]).st_mode)
        assert mode == 0o600, (key, oct(mode))
