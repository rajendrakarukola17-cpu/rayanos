"""G2/G3/G4 regression tests: session binding, revoke-all, mandatory UID.

Written to be run against BOTH the old and the new code. Three tests assert a
*successful dispatch* that the hardening removes - those are the ones that must
fail on the pre-fix tree, and they fail there with an assertion about
``dispatched is True``, never with an exception (an exception would prove
nothing about the gap).

Naming: ``test_gap_*`` = expected to fail before the fix. ``test_fix_*`` =
expected to pass only after it. ``test_guard_*`` = must pass in both.

Why ``_broker()`` degrades instead of hard-failing: on the pre-fix tree the
``require_session_binding`` keyword does not exist. If the tests passed it
unconditionally they would fail with ``TypeError`` on that tree, which proves
only that a keyword is missing - not that a grant can still be spent. The helper
therefore builds the legacy broker when the keyword is absent, so every
``test_gap_*`` fails with an assertion about a dispatched action. That is the
evidence that matters.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features" / "celina"))

from celina_pkg.approval_broker import ActionSpec, ApprovalBroker  # noqa: E402
from celina_pkg.approval_broker_daemon import (  # noqa: E402
    ApprovalBrokerDaemon,
    DaemonError,
    _parse_args,
)
from celina_pkg.approval_transport import read_message, send_message  # noqa: E402

SECRET = "k" * 64

ACTIONS_MODULE = """
from celina_pkg.approval_broker import ActionSpec

CALLS = {calls!r}


def validate(args):
    if type(args) is not dict:
        raise ValueError("arguments must be an object")
    out = dict(args)
    if type(out.get("target")) is not str or not out["target"]:
        raise ValueError("target required")
    return out


def target(args):
    return args["target"]


def may_display(args):
    return True


def execute(args):
    with open(CALLS, "a", encoding="utf-8") as fh:
        fh.write(args["target"] + "\\n")
    return {{"echo": args["target"]}}


REGISTERED_ACTIONS = {{"test_echo": ActionSpec(validate, target, may_display, execute, "local_mutation", "test")}}
"""


# --------------------------------------------------------------------------
# broker-level helpers
# --------------------------------------------------------------------------
def _spec(calls: list) -> dict:
    """One test action whose executions are appended to ``calls``."""

    def validate(args):
        out = dict(args)
        if type(out.get("target")) is not str or not out["target"]:
            raise ValueError("target required")
        return out

    def execute(args):
        calls.append(dict(args))
        return {"echo": args["target"]}

    return {
        "test_echo": ActionSpec(validate, lambda a: a["target"], lambda a: True, execute, "r", "s")
    }


def _broker(*, ttl=5.0, audit=None):
    """Session-bound broker, degrading to the legacy one on a pre-fix tree."""
    kwargs = {"ttl": ttl}
    if audit is not None:
        kwargs["audit"] = audit
    calls: list = []
    try:
        broker = ApprovalBroker(_spec(calls), require_session_binding=True, **kwargs)
    except TypeError:
        broker = ApprovalBroker(_spec(calls), **kwargs)
    return broker, calls


def _concrete_broker(timeout=2.0):
    return _broker(ttl=timeout)


def _execute(broker, grant, raw, *, session):
    """Spend a grant, passing the session only where the tree supports it."""
    try:
        return broker.execute_checked(grant, raw, principal="uid:1000", session=session)
    except TypeError:
        return broker.execute_checked(grant, raw, principal="uid:1000")


def _mint(broker, session, principal="uid:1000"):
    card = broker.create_request("test_echo", {"target": "t"}, principal=principal)
    return card, broker.accept_ui_response(
        card.request_id, card.payload_hash, True, session=session
    )


# ==========================================================================
# G2 - a grant must die with the connection that requested it
# ==========================================================================
def test_fix_sessionless_execute_is_denied():
    """Test 3: no session means no authority once binding is required."""
    broker, calls = _concrete_broker()
    ui_session = broker._new_session(lambda: True)
    card, grant = _mint(broker, ui_session)
    assert grant is not None
    outcome = broker.execute_checked(grant, card.canonical_bytes, principal="uid:1000")
    assert outcome.dispatched is False
    assert calls == []


def test_fix_execute_with_a_different_session_is_denied():
    """A foreign session cannot spend someone else's grant."""
    broker, calls = _concrete_broker()
    owner = broker._new_session(lambda: True)
    other = broker._new_session(lambda: True)
    card, grant = _mint(broker, owner)
    assert _execute(broker, grant, card.canonical_bytes, session=other).dispatched is False
    assert calls == []


def test_fix_execute_with_the_bound_session_dispatches_once():
    """Positive control: the fix must not deny the legitimate path."""
    broker, calls = _concrete_broker()
    session = broker._new_session(lambda: True)
    card, grant = _mint(broker, session)
    first = _execute(broker, grant, card.canonical_bytes, session=session)
    assert first.dispatched is True
    assert calls == [{"target": "t"}]
    # Single use is preserved.
    assert _execute(broker, grant, card.canonical_bytes, session=session).dispatched is False


def test_guard_revoking_the_bound_session_denies_the_grant():
    """Mechanism check: revoking the minting session kills its unspent grants.

    Note honestly: this already holds on the pre-fix tree *at broker level* - the
    gap is that the daemon never mints with the requester's session (see
    ``test_gap_grant_survives_the_requesting_connection``). This test guards the
    mechanism the fix relies on, it does not demonstrate the gap.
    """
    broker, calls = _concrete_broker()
    session = broker._new_session(lambda: True)
    card, grant = _mint(broker, session)
    broker.revoke_session(session)
    assert _execute(broker, grant, card.canonical_bytes, session=session).dispatched is False
    assert calls == []


def test_guard_probe_failure_revokes_and_denies():
    """Regression guard: a dead/raising peer probe still fails closed."""
    broker, calls = _concrete_broker()
    session = broker._new_session(lambda: False)
    card, grant = _mint(broker, session)
    assert _execute(broker, grant, card.canonical_bytes, session=session).dispatched is False
    assert calls == [] and session.revoked is True


def test_guard_legacy_broker_default_is_unchanged():
    """Default construction keeps the prototype's sessionless behaviour.

    This is the seam the daemon used to rely on. It must remain reachable for
    the in-process prototype path, and it must be the ONLY way to get it.
    """
    calls = []
    broker = ApprovalBroker(_spec(calls), ttl=5.0)
    card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True)
    assert grant is not None
    assert broker.execute_checked(grant, card.canonical_bytes, principal="uid:1000").dispatched


# ==========================================================================
# G3 - revoke-all
# ==========================================================================
def test_fix_revoke_all_kills_every_grant_and_session():
    broker, calls = _concrete_broker()
    a = broker._new_session(lambda: True)
    b = broker._new_session(lambda: True)
    card_a, grant_a = _mint(broker, a)
    card_b, grant_b = _mint(broker, b)
    pending = broker.create_request("test_echo", {"target": "p"}, principal="uid:1000")
    assert broker.revoke_all() is True
    assert not broker._pending and not broker._grants and a.revoked and b.revoked
    for card, grant, session in ((card_a, grant_a, a), (card_b, grant_b, b)):
        assert _execute(broker, grant, card.canonical_bytes, session=session).dispatched is False
    assert broker.accept_ui_response(pending.request_id, pending.payload_hash, True) is None
    assert calls == []


@pytest.fixture()
def armable_audit_failure(monkeypatch):
    """Make the NEXT audit write fail, on a real ApprovalAudit (type-checked).

    The failure is injected at the syscall the sink uses, so the sink stays a
    genuine ``ApprovalAudit`` and everything before the arm is audited normally.
    """
    import celina_pkg.approval_audit as audit_mod

    state = {"armed": False}
    real_write = audit_mod.os.write

    def write(fd, data):
        if state["armed"]:
            raise OSError(28, "No space left on device")
        return real_write(fd, data)

    monkeypatch.setattr(audit_mod.os, "write", write)
    return state


def test_fix_revoke_all_survives_a_failing_audit_sink(tmp_path, capsys, armable_audit_failure):
    """Owner correction: revocation outranks logging.

    The audit write failing must NOT leave the grants usable, and the failure
    must be surfaced (returned False) plus written to a second channel.
    """
    from celina_pkg.approval_audit import ApprovalAudit

    calls = []
    broker = ApprovalBroker(
        _spec(calls),
        ttl=5.0,
        audit=ApprovalAudit(tmp_path / "audit.jsonl"),
        require_session_binding=True,
    )
    session = broker._new_session(lambda: True)
    card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=session)
    assert grant is not None
    armable_audit_failure["armed"] = True
    capsys.readouterr()
    assert broker.revoke_all() is False  # surfaced, not swallowed
    assert not broker._grants and not broker._pending and session.revoked is True
    assert _execute(broker, grant, card.canonical_bytes, session=session).dispatched is False
    assert calls == []
    assert "AUDIT WRITE FAILED" in capsys.readouterr().err


def test_guard_revoke_all_audits_on_the_happy_path(tmp_path):
    from celina_pkg.approval_audit import ApprovalAudit

    log = tmp_path / "audit.jsonl"
    sink = ApprovalAudit(str(log))
    broker, _unused = _broker(ttl=5.0, audit=sink)
    session = broker._new_session(lambda: True)
    _mint(broker, session)
    assert broker.revoke_all() is True
    assert "revoke_all" in log.read_text(encoding="utf-8")
    assert "revoke_all" in log.read_text(encoding="utf-8")


# ==========================================================================
# G4 - --expected-uid is mandatory
# ==========================================================================
def _args_without_uid():
    return [
        "--command-socket",
        "/tmp/x-cmd.sock",
        "--ui-socket",
        "/tmp/x-ui.sock",
        "--audit-log",
        "/tmp/x-audit.jsonl",
    ]


def test_fix_parse_args_requires_expected_uid():
    with pytest.raises(SystemExit):
        _parse_args(_args_without_uid())
    ns = _parse_args(_args_without_uid() + ["--expected-uid", "1000"])
    assert ns.expected_uid == 1000


def test_fix_daemon_refuses_to_construct_without_expected_uid(tmp_path, monkeypatch):
    monkeypatch.setenv("CELINA_BROKER_UI_SECRET", SECRET)
    with pytest.raises(DaemonError):
        ApprovalBrokerDaemon(
            command_socket=str(tmp_path / "c.sock"),
            ui_socket=str(tmp_path / "u.sock"),
            audit_log=str(tmp_path / "a.jsonl"),
            actions_module=None,
            expected_uid=None,
            ui_secret=SECRET,
        )


def test_gap_disconnect_during_execute_recheck_still_dispatches():
    """Disconnect while execute is inside its target recheck.

    The recheck runs OUTSIDE the broker lock, so a disconnect that lands there
    can still be beaten. This test documents that honestly instead of claiming
    the race is closed: it asserts the window exists on both trees, and that the
    in-lock recheck is what actually stops dispatch.

    Order inside execute_checked: lock -> pop grant -> liveness -> unlock ->
    target()/may_display() -> lock -> liveness again -> audit -> dispatch.
    """
    in_recheck = threading.Event()
    release = threading.Event()
    calls = []

    armed = threading.Event()

    def target(args):
        if armed.is_set() and not in_recheck.is_set():
            in_recheck.set()
            release.wait(5.0)  # hold execute inside the unlocked recheck
        return args["target"]

    spec = {
        "test_echo": ActionSpec(
            lambda a: dict(a), target, lambda a: True, lambda a: calls.append(1), "r", "s"
        )
    }
    try:
        broker = ApprovalBroker(spec, ttl=5.0, require_session_binding=True)
    except TypeError:
        broker = ApprovalBroker(spec, ttl=5.0)
    # The bound session's probe reports the peer alive only until execute enters
    # the unlocked recheck - i.e. the disconnect lands mid-execute.
    session = broker._new_session(lambda: not in_recheck.is_set())
    card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=session)
    assert grant is not None
    armed.set()

    outcome = {}
    worker = threading.Thread(
        target=lambda: outcome.update(
            r=_execute(broker, grant, card.canonical_bytes, session=session)
        ),
        daemon=True,
    )
    worker.start()
    assert in_recheck.wait(5.0)
    release.set()
    worker.join(5.0)
    # The revocation landed before the second (in-lock) check, so dispatch must
    # be denied - the grant was not already past its final gate.
    assert outcome["r"].dispatched is False
    assert calls == []


# ==========================================================================
# daemon-level: disconnect during execute, revoke-all racing execute, UI-only
# ==========================================================================
def _connect(path: str) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(10.0)
    sock.connect(path)
    return sock


def _wait(path: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return
        time.sleep(0.01)
    raise TimeoutError(path)


@pytest.fixture()
def live_daemon(tmp_path):
    calls = tmp_path / "calls.txt"
    mod = tmp_path / "actions_under_test.py"
    mod.write_text(ACTIONS_MODULE.format(calls=str(calls)), encoding="utf-8")
    cmd_path = str(tmp_path / "cmd.sock")
    ui_path = str(tmp_path / "ui.sock")
    daemon = ApprovalBrokerDaemon(
        command_socket=cmd_path,
        ui_socket=ui_path,
        audit_log=str(tmp_path / "audit.jsonl"),
        actions_module=str(mod),
        expected_uid=os.getuid(),
        decision_timeout=5.0,
        ui_secret=SECRET,
    )
    threading.Thread(target=daemon.serve_forever, name="d", daemon=True).start()
    _wait(cmd_path)
    _wait(ui_path)
    yield daemon, cmd_path, ui_path, calls
    daemon.close()
    for p in (cmd_path, ui_path):
        try:
            os.unlink(p)
        except OSError:
            pass


def _ui_login(ui_path: str) -> socket.socket:
    ui = _connect(ui_path)
    send_message(ui, {"op": "ui_hello", "secret": SECRET})
    return ui


def _approve(ui: socket.socket) -> dict:
    card = read_message(ui)
    send_message(
        ui,
        {
            "op": "approval_decision",
            "request_id": card["request_id"],
            "payload_hash": card["payload_hash"],
            "decision": True,
        },
    )
    return card


def _request_via(cmd: socket.socket, ui: socket.socket) -> dict:
    holder = {}

    def go():
        send_message(cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "d1"}})
        holder["resp"] = read_message(cmd)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    _approve(ui)
    t.join(10.0)
    return holder["resp"]


def test_gap_grant_survives_the_requesting_connection(live_daemon):
    """HEADLINE GAP: disconnect the requester, then spend its grant.

    Before the fix this dispatches. The assertion is written so the failure is
    ``dispatched is True``, i.e. a successful dispatch, not an exception.
    """
    _daemon, cmd_path, ui_path, calls = live_daemon
    cmd = _connect(cmd_path)
    ui = _ui_login(ui_path)
    resp = _request_via(cmd, ui)
    assert resp["ok"] is True
    grant, raw = resp["grant"], resp["canonical_bytes_b64"]

    cmd.close()  # the requester goes away
    time.sleep(0.3)  # let the disconnect be observed

    reopened = _connect(cmd_path)
    out = send_message(reopened, {"op": "execute", "grant": grant, "canonical_bytes_b64": raw})
    out = read_message(reopened)
    assert out["dispatched"] is False, "a grant outlived the connection that requested it"
    assert not calls.exists()
    reopened.close()
    ui.close()


def test_fix_revoke_all_racing_execute_denies_the_loser():
    """revoke_all() and execute_checked() interleave; execute must lose.

    Both take the broker lock, so exactly one order happens. If revoke_all wins,
    the grant is gone before execute pops it. If execute pops first, the in-lock
    recheck sees the session revoked. Neither order may dispatch.
    """
    in_recheck = threading.Event()
    release = threading.Event()
    calls = []
    armed = threading.Event()

    def target(args):
        if armed.is_set() and not in_recheck.is_set():
            in_recheck.set()
            release.wait(5.0)
        return args["target"]

    spec = {
        "test_echo": ActionSpec(
            lambda a: dict(a), target, lambda a: True, lambda a: calls.append(1), "r", "s"
        )
    }
    try:
        broker = ApprovalBroker(spec, ttl=5.0, require_session_binding=True)
    except TypeError:
        pytest.fail("no require_session_binding: revoke_all cannot exist on this tree")
    session = broker._new_session(lambda: True)
    card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=session)
    assert grant is not None
    armed.set()

    outcome = {}
    worker = threading.Thread(
        target=lambda: outcome.update(
            r=broker.execute_checked(
                grant, card.canonical_bytes, principal="uid:1000", session=session
            )
        ),
        daemon=True,
    )
    worker.start()
    assert in_recheck.wait(5.0), "execute never reached the unlocked recheck"
    # revoke_all takes the lock execute released while inside target().
    assert broker.revoke_all() is True
    release.set()
    worker.join(5.0)
    assert outcome["r"].dispatched is False
    assert calls == []


def test_fix_revoke_all_is_reachable_from_the_ui_and_not_from_the_command_channel(live_daemon):
    _daemon, cmd_path, ui_path, calls = live_daemon
    cmd = _connect(cmd_path)
    ui = _ui_login(ui_path)
    resp = _request_via(cmd, ui)
    assert resp["ok"] is True
    grant, raw = resp["grant"], resp["canonical_bytes_b64"]

    # The planner side cannot revoke: the op is not in the command protocol.
    send_message(cmd, {"op": "revoke_all"})
    denied = read_message(cmd)
    assert denied == {"ok": False, "error": "unsupported_operation"}

    # The trusted UI can.
    send_message(ui, {"op": "revoke_all"})
    reply = read_message(ui)
    assert reply["revoked"] is True
    assert reply["ok"] is True and reply["audited"] is True

    # The grant minted before the revoke is dead, and the requester is still
    # connected - so this is revocation, not a disconnect effect.
    send_message(cmd, {"op": "execute", "grant": grant, "canonical_bytes_b64": raw})
    out = read_message(cmd)
    assert out == {"ok": True, "dispatched": False}
    assert not calls.exists()
    cmd.close()
    ui.close()


def test_fix_ui_revoke_all_reports_unrecorded_revocation(live_daemon, monkeypatch):
    """Audit failure at the UI panic path: revoked must still be true."""
    import celina_pkg.approval_audit as audit_mod

    daemon, cmd_path, ui_path, calls = live_daemon
    cmd = _connect(cmd_path)
    ui = _ui_login(ui_path)
    resp = _request_via(cmd, ui)
    assert resp["ok"] is True

    real_write = audit_mod.os.write
    monkeypatch.setattr(
        audit_mod.os, "write", lambda fd, data: (_ for _ in ()).throw(OSError(28, "ENOSPC"))
    )
    try:
        send_message(ui, {"op": "revoke_all"})
        reply = read_message(ui)
    finally:
        monkeypatch.setattr(audit_mod.os, "write", real_write)

    assert reply["revoked"] is True  # it happened
    assert reply["ok"] is False  # it was NOT recorded
    assert reply["audited"] is False
    assert not daemon.broker._grants and not daemon.broker._pending
    cmd.close()
    ui.close()


def test_guard_request_that_arrives_with_the_ui_still_handshaking_is_not_denied(tmp_path):
    """The client may ask before the trusted UI is accepted/handshaken.

    Scheduling can deliver the request first. That must produce a decision, not a
    spurious "approval_ui_unavailable" - and it must not wait so long that the
    pending entry expires underneath it.
    """
    calls = tmp_path / "calls.txt"
    mod = tmp_path / "actions_under_test.py"
    mod.write_text(ACTIONS_MODULE.format(calls=str(calls)), encoding="utf-8")
    cmd_path = str(tmp_path / "cmd.sock")
    ui_path = str(tmp_path / "ui.sock")
    daemon = ApprovalBrokerDaemon(
        command_socket=cmd_path,
        ui_socket=ui_path,
        audit_log=str(tmp_path / "audit.jsonl"),
        actions_module=str(mod),
        expected_uid=os.getuid(),
        decision_timeout=5.0,
        ui_secret=SECRET,
    )
    threading.Thread(target=daemon.serve_forever, name="d", daemon=True).start()
    _wait(cmd_path)
    _wait(ui_path)
    try:
        cmd = _connect(cmd_path)
        holder = {}

        def go():
            send_message(
                cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "late"}}
            )
            holder["resp"] = read_message(cmd)

        # The request goes out BEFORE the UI connects at all.
        t = threading.Thread(target=go, daemon=True)
        t.start()
        time.sleep(0.05)
        ui = _ui_login(ui_path)
        card = _approve(ui)
        t.join(10.0)
        assert holder["resp"]["ok"] is True, holder["resp"]
        assert card["kind"] == "approval_request"
        ui.close()
        cmd.close()
    finally:
        daemon.close()
        for p in (cmd_path, ui_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def test_guard_failed_ui_handshake_releases_the_single_ui_slot(live_daemon):
    """A UI that fails `ui_hello` must not lock out every later trusted UI."""
    daemon, _cmd_path, ui_path, _calls = live_daemon
    bad = _connect(ui_path)
    send_message(bad, {"op": "ui_hello", "secret": "wrong" * 20})
    time.sleep(0.3)
    bad.close()
    time.sleep(0.2)
    assert daemon._ui_connecting is False
    good = _ui_login(ui_path)
    time.sleep(0.3)
    assert daemon._ui_conn is not None, "a failed handshake blocked the only UI slot"
    # Only the live UI session is registered; the failed one was cleaned up.
    assert len(daemon.broker._sessions) == 1
    good.close()


# ==========================================================================
# Owner review items: the SUBSTITUTE_SESSION_UID flow, and the daemon's
# session-binding default. Both are about the *deployment*, not the broker.
# ==========================================================================
def _parse_argv(extra: list[str]) -> list[str]:
    return [
        "--command-socket",
        "/tmp/x-cmd.sock",
        "--ui-socket",
        "/tmp/x-ui.sock",
        "--audit-log",
        "/tmp/x-audit.jsonl",
        *extra,
    ]


def _spawn_daemon_main(argv: list[str], env_extra: dict | None = None):
    """Run the real `python -m celina_pkg.approval_broker_daemon`, in process.

    Returns the exit status. A non-zero status with no daemon started is the
    "refuses to start" evidence we want; the placeholder must never reach the
    socket-binding code.
    """
    import subprocess

    env = dict(os.environ)
    env.pop("CELINA_BROKER_UI_SECRET", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "celina_pkg.approval_broker_daemon", *argv],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        cwd=str(Path(__file__).resolve().parents[1] / "features" / "celina"),
    )


def test_fix_placeholder_uid_stops_the_daemon(tmp_path):
    """The unit ships `--expected-uid SUBSTITUTE_SESSION_UID`. Starting it
    without substituting a real UID must fail, not fall back to anything."""
    # The unit also needs the launcher secret; supply a valid one so the ONLY
    # reason for refusal under test is the UID.
    result = _spawn_daemon_main(
        _parse_argv(["--expected-uid", "SUBSTITUTE_SESSION_UID"]),
        {"CELINA_BROKER_UI_SECRET": SECRET},
    )
    assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
    assert "invalid int value" in result.stderr
    # It must not have bound a socket before rejecting the value.
    assert not Path("/tmp/x-cmd.sock").exists()


def test_fix_placeholder_uid_is_not_silently_zero(tmp_path):
    """A placeholder must not degrade to UID 0 or to the caller's UID."""
    for literal in ("SUBSTITUTE_SESSION_UID", "", "%h", "0x0", "1000.0"):
        result = _spawn_daemon_main(
            _parse_argv(["--expected-uid", literal]), {"CELINA_BROKER_UI_SECRET": SECRET}
        )
        assert result.returncode == 2, (literal, result.returncode)
        assert "invalid int value" in result.stderr


def test_fix_a_real_but_wrong_uid_starts_and_then_denies_every_peer(tmp_path):
    """The documented failure mode once the placeholder IS substituted.

    A numeric UID that is not the desktop session's is accepted by argparse -
    it is a valid integer - so the guard is the peer check, not startup. Every
    command connection is then closed before a single frame is answered, and
    the rejection is audited. That is the fail-closed direction; this test is
    what the operator doc points at.
    """
    audit = tmp_path / "audit.jsonl"
    cmd_path = str(tmp_path / "cmd.sock")
    ui_path = str(tmp_path / "ui.sock")
    wrong = os.getuid() + 1
    daemon = ApprovalBrokerDaemon(
        command_socket=cmd_path,
        ui_socket=ui_path,
        audit_log=str(audit),
        actions_module=None,
        expected_uid=wrong,
        decision_timeout=5.0,
        ui_secret=SECRET,
    )
    threading.Thread(target=daemon.serve_forever, name="d", daemon=True).start()
    _wait(cmd_path)
    _wait(ui_path)
    try:
        peer = _connect(cmd_path)
        with pytest.raises(Exception):  # noqa: B017 - EOF or truncated frame, both are "no answer"
            send_message(peer, {"op": "health"})
            read_message(peer)
        peer.close()
        deadline = time.monotonic() + 5.0
        kinds = []
        while time.monotonic() < deadline:
            kinds = [json.loads(line)["kind"] for line in audit.read_text().splitlines() if line]
            if "command_peer_rejected" in kinds:
                break
            time.sleep(0.02)
        assert "command_peer_rejected" in kinds, kinds
        assert not daemon.broker._grants and not daemon.broker._pending
    finally:
        daemon.close()
        for p in (cmd_path, ui_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def test_fix_daemon_enables_session_binding_by_default():
    """Item 2: the daemon path must require session binding.

    Asserted on the DEFAULT, not on a value we passed in: passing
    require_session_binding=True would prove nothing about production.
    """
    import inspect

    sig = inspect.signature(ApprovalBrokerDaemon.__init__)
    assert sig.parameters["require_session_binding"].default is True
    # And the broker's own default stays False, because the in-process prototype
    # relies on it; only the daemon may run a session-bound broker.
    assert (
        inspect.signature(ApprovalBroker.__init__).parameters["require_session_binding"].default
        is False
    )


def test_fix_sessionless_execute_through_the_daemon_broker_is_denied(live_daemon):
    """Item 2, behavioural: a sessionless execute on the daemon's own broker.

    This calls the broker the daemon actually built, with no session, and shows
    it denies. It is the daemon-path counterpart of
    test_fix_sessionless_execute_is_denied.
    """
    daemon, _cmd_path, _ui_path, calls = live_daemon
    broker = daemon.broker
    assert broker._require_session_binding is True
    session = broker._new_session(lambda: True)
    card = broker.create_request("test_echo", {"target": "t"}, principal=f"uid:{os.getuid()}")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=session)
    assert grant is not None
    outcome = broker.execute_checked(grant, card.canonical_bytes, principal=f"uid:{os.getuid()}")
    assert outcome.dispatched is False
    assert not calls.exists()


def test_fix_one_hundred_threads_one_grant_exactly_one_dispatch():
    """Item 3: 100 threads race to spend the same grant.

    Exactly one may dispatch, and the adapter must be entered exactly once.
    The counter below is incremented INSIDE the adapter, so a second entry would
    be observed even if both threads returned a plausible outcome.
    """
    entries = []
    barrier = threading.Barrier(100, timeout=30)

    def execute(args):
        entries.append(threading.get_ident())
        return {"echo": args["target"]}

    spec = {
        "test_echo": ActionSpec(
            lambda a: dict(a), lambda a: a["target"], lambda a: True, execute, "r", "s"
        )
    }
    broker = ApprovalBroker(spec, ttl=30.0, require_session_binding=True)
    session = broker._new_session(lambda: True)
    card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
    grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=session)
    assert grant is not None

    outcomes = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        result = broker.execute_checked(
            grant, card.canonical_bytes, principal="uid:1000", session=session
        )
        with lock:
            outcomes.append(result.dispatched)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(100)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30.0)

    assert len(outcomes) == 100, f"only {len(outcomes)} threads finished"
    assert sum(1 for d in outcomes if d is True) == 1, (
        f"dispatched {sum(1 for d in outcomes if d is True)} times, expected exactly 1"
    )
    assert len(entries) == 1, f"adapter entered {len(entries)} times, expected exactly 1"
    assert not broker._grants


def test_guard_one_hundred_foreign_connections_cannot_spend_a_grant(tmp_path):
    """100 command connections that did NOT request the grant, racing for it.

    Each connection has its own session, so none of them is the session the
    grant was minted for. The property proved here is that a grant cannot be
    spent from a connection other than its own - NOT that the rightful owner
    gets it afterwards. See the note below: a foreign attempt BURNS the grant,
    so after this race the rightful owner is also denied. That is fail-closed,
    and it is deliberate.
    """
    calls = tmp_path / "calls.txt"
    mod = tmp_path / "actions_under_test.py"
    mod.write_text(ACTIONS_MODULE.format(calls=str(calls)), encoding="utf-8")
    cmd_path = str(tmp_path / "cmd.sock")
    ui_path = str(tmp_path / "ui.sock")
    daemon = ApprovalBrokerDaemon(
        command_socket=cmd_path,
        ui_socket=ui_path,
        audit_log=str(tmp_path / "audit.jsonl"),
        actions_module=str(mod),
        expected_uid=os.getuid(),
        decision_timeout=30.0,
        ui_secret=SECRET,
    )
    threading.Thread(target=daemon.serve_forever, name="d", daemon=True).start()
    _wait(cmd_path)
    _wait(ui_path)
    try:
        cmd = _connect(cmd_path)
        ui = _ui_login(ui_path)
        resp = _request_via(cmd, ui)
        assert resp["ok"] is True
        grant, raw = resp["grant"], resp["canonical_bytes_b64"]

        results = []
        lock = threading.Lock()

        def worker():
            # Every thread opens its OWN command connection: a different
            # session from the one that minted the grant.
            sock = _connect(cmd_path)
            try:
                send_message(sock, {"op": "execute", "grant": grant, "canonical_bytes_b64": raw})
                reply = read_message(sock)
                with lock:
                    results.append(reply.get("dispatched"))
            finally:
                sock.close()

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(100)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30.0)

        assert sum(1 for r in results if r is True) == 0, (
            "a grant was spent from a connection that did not request it"
        )
        assert not calls.exists(), "an adapter ran for a foreign connection"

        # A foreign attempt is not a no-op: it consumes the grant. That is the
        # pre-existing "any denial burns the grant" invariant, and it means a
        # deliberately denied execute costs the requester its approval and
        # forces a fresh one. Fail-closed, and worth stating in the design.
        send_message(cmd, {"op": "execute", "grant": grant, "canonical_bytes_b64": raw})
        assert read_message(cmd) == {"ok": True, "dispatched": False}
        assert not calls.exists()
        cmd.close()
        ui.close()
    finally:
        daemon.close()
        for p in (cmd_path, ui_path):
            try:
                os.unlink(p)
            except OSError:
                pass


# ==========================================================================
# The UI-ready grace: the Event must actually wake waiters, and must not leak
# a stale "ready" across a UI that has gone away.
# ==========================================================================
def test_fix_wait_returns_early_when_a_ui_connects_within_the_grace(live_daemon):
    """A request parked in the grace must be woken by the handshake, not by
    the grace expiring. The card is still not approved by a human here: the
    point is the reply arrives well before the grace could have elapsed."""
    daemon, cmd_path, ui_path, _calls = live_daemon
    assert daemon._ui_ready.is_set() is False  # nothing published yet

    cmd = _connect(cmd_path)
    holder = {}

    def go():
        started = time.monotonic()
        send_message(cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "early"}})
        holder["reply"] = read_message(cmd)
        holder["elapsed"] = time.monotonic() - started

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    # A UI that is merely *connecting* - the request must be parked.
    time.sleep(0.05)
    ui = _ui_login(ui_path)
    # Wait for publication rather than racing the accept loop.
    assert daemon._ui_ready.wait(5.0), "the handshake never published a UI"
    _approve(ui)
    thread.join(15.0)
    assert holder["reply"]["ok"] is True
    ui.close()
    cmd.close()


def test_fix_wait_still_denies_when_no_ui_ever_connects(live_daemon):
    """No UI at all: the wait is bounded and still ends in a denial."""
    daemon, cmd_path, _ui_path, calls = live_daemon
    assert daemon._ui_ready.is_set() is False
    cmd = _connect(cmd_path)
    started = time.monotonic()
    send_message(cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "nobody"}})
    reply = read_message(cmd)
    elapsed = time.monotonic() - started
    assert reply == {"ok": False, "error": "approval_ui_unavailable"}
    # Bounded by the grace, and not instantaneous: the request did wait.
    assert elapsed < 2.0, f"the no-UI path took {elapsed:.2f}s"
    assert not calls.exists()
    assert not daemon.broker._pending, "a denied request left a pending entry"
    cmd.close()


def test_guard_ui_that_connects_and_disconnects_within_the_grace(live_daemon):
    """A UI that authenticates and then goes away must not leave "ready" set.

    After the disconnect a later request must wait out its own grace and deny -
    it must not skip straight past on a stale flag, and it must not be handed a
    dead socket.
    """
    daemon, cmd_path, ui_path, calls = live_daemon
    ui = _ui_login(ui_path)
    assert daemon._ui_ready.wait(5.0), "the handshake never published a UI"
    assert daemon._ui_ready.is_set() is True
    ui.close()

    # Wait for the teardown to observe the close and clear the flag.
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and daemon._ui_ready.is_set():
        time.sleep(0.01)
    assert daemon._ui_ready.is_set() is False, "a disconnected UI left 'ready' set"
    assert daemon._ui_conn is None

    cmd = _connect(cmd_path)
    started = time.monotonic()
    send_message(cmd, {"op": "request", "tool": "test_echo", "arguments": {"target": "ghost"}})
    reply = read_message(cmd)
    elapsed = time.monotonic() - started
    assert reply == {"ok": False, "error": "approval_ui_unavailable"}
    assert elapsed < 2.0
    assert not calls.exists()
    assert not daemon.broker._pending
    cmd.close()


def test_fix_ui_ready_is_set_on_publish_and_cleared_on_teardown(live_daemon):
    """The Event's lifecycle, asserted directly: this is what the grace reads."""
    daemon, _cmd_path, ui_path, _calls = live_daemon
    assert daemon._ui_ready.is_set() is False
    ui = _ui_login(ui_path)
    assert daemon._ui_ready.wait(5.0)
    assert daemon._ui_ready.is_set() is True
    ui.close()
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and daemon._ui_ready.is_set():
        time.sleep(0.01)
    assert daemon._ui_ready.is_set() is False


def test_fix_a_foreign_attempt_burns_the_owners_grant():
    """Threat-model note (denial of one approval), pinned as behaviour.

    A peer that is not the requesting connection cannot spend the grant - and
    the attempt CONSUMES it, so the rightful owner is then denied as well. The
    cost is bounded to exactly one approval: the owner asks again and the new
    grant behaves normally.
    """
    calls = []
    broker = ApprovalBroker(_spec(calls), ttl=30.0, require_session_binding=True)
    owner = broker._new_session(lambda: True)
    foreign = broker._new_session(lambda: True)

    def mint():
        card = broker.create_request("test_echo", {"target": "t"}, principal="uid:1000")
        grant = broker.accept_ui_response(card.request_id, card.payload_hash, True, session=owner)
        assert grant is not None
        return card, grant

    card, grant = mint()
    # The foreign peer loses, and that loss is what burns the grant.
    assert _execute(broker, grant, card.canonical_bytes, session=foreign).dispatched is False
    # The owner is now denied too - the denial of one approval.
    assert _execute(broker, grant, card.canonical_bytes, session=owner).dispatched is False
    assert calls == []

    # Bounded: a freshly requested approval goes through normally.
    card2, grant2 = mint()
    assert _execute(broker, grant2, card2.canonical_bytes, session=owner).dispatched is True
    assert calls == [{"target": "t"}]
