# Approval broker: `--expected-uid` and the `SUBSTITUTE_SESSION_UID` placeholder

Operator-facing note for `system/systemd/celina-approval-broker.service` and
`celina_pkg.approval_broker_daemon`. Companion to
`GATE47_AGENT3_DESIGN.md` §G4 and to the session-binding work in PR #138.

---

## 1. What the placeholder is, and why it exists

The shipped unit is **default-off** and carries a deliberate placeholder:

```
ExecStart=%h/.local/share/celina/venv/bin/python -m celina_pkg.approval_broker_daemon \
    --command-socket ... --ui-socket ... --audit-log ... \
    --expected-uid SUBSTITUTE_SESSION_UID \
    --decision-timeout 60
```

`--expected-uid` names **the desktop-session UID this broker serves**. The
daemon compares every command- and UI-channel peer's `SO_PEERCRED` UID against
it and closes anything that does not match.

The value cannot be baked into the repository. It is a per-host fact, and a
wrong-but-plausible default is worse than an obvious placeholder: it would make
the unit look wired while authorising nobody, or — if it defaulted to the
broker's own UID — compare every caller against itself and authorise every
same-UID process unconditionally. That second failure is exactly what PR #138
removed: there is no `os.getuid()` fallback any more. `--expected-uid` is
`required=True` in argparse, and the constructor raises `DaemonError` if it is
`None`.

## 2. Who substitutes the real UID, and when

**The owner, by hand, at the moment they decide to enable the broker.** Not the
installer, not a systemd drop-in, not the package.

The sequence, which is the unit's own header comment (§5 of the unit):

1. **Owner** installs Celina normally. The unit is not part of that install.
2. **Owner** creates the launcher environment file, mode 0600:
   `~/.config/celina/approval-broker.env` containing
   `CELINA_BROKER_UI_SECRET=<openssl rand -hex 32>`.
3. **Owner** decides which trusted actions, if any, this host may dispatch. The
   default is zero actions, which authorises nothing.
4. **Owner edits the unit** and replaces `SUBSTITUTE_SESSION_UID` with the
   numeric UID of the desktop session (`id -u`, and it must equal the
   non-root UID the broker runs as).
5. **Owner** wires or omits `--actions-module`, adds an `[Install]` section if
   they want it enableable, then `systemctl --user daemon-reload` and
   `systemctl --user enable --now celina-approval-broker.service`.
6. **Owner** hands the same secret to the trusted UI process out of band —
   never to the router, never to the assistant.

Between steps 4 and 6 the daemon is a working process that authorises nothing
useful, which is the intended intermediate state.

There is **no automation** that substitutes this value, and none should be
added: substituting it correctly requires knowing which UID is the trust
boundary, which is a deployment decision, not a build step.

## 3. What happens if the placeholder is left in place

The daemon **refuses to start**, and it does so before binding a socket.

```
$ python -m celina_pkg.approval_broker_daemon \
    --command-socket ... --ui-socket ... --audit-log ... \
    --expected-uid SUBSTITUTE_SESSION_UID
approval_broker_daemon.py: error: argument --expected-uid: invalid int value: 'SUBSTITUTE_SESSION_UID'
$ echo $?
2
```

`SUBSTITUTE_SESSION_UID` is not an integer, so `argparse` rejects it with exit
status **2**. The unit then shows `failed` under systemd, `Restart=on-failure`
retries `RestartSec=5`, and the retries fail the same way. Nothing listens,
nothing is authorised.

The same holds for every other non-integer a tired operator might type: an empty
string, `%h`, `0x0`, `1000.0`. Each is exit 2. None of them degrade to UID 0 and
none of them fall back to the caller's own UID.

Pinned by tests in `tests/test_gate47_session_binding_and_revoke_all.py`:

- `test_fix_placeholder_uid_stops_the_daemon` — exit 2, message names the
  argument, and no socket was created.
- `test_fix_placeholder_uid_is_not_silently_zero` — five literal variants, all
  exit 2.
- `test_fix_daemon_refuses_to_construct_without_expected_uid` — the API-level
  guard, independent of argparse.

## 4. The failure mode after substitution: wrong but valid integer

A **numeric** UID that is not the session's passes argparse — it is a valid
integer — so the guard moves to the peer check. The daemon starts, then closes
every command connection before answering a single frame and audits the reason:

```json
{"kind": "command_peer_rejected", "uid": 1, "seq": 0, ...}
```

This is fail-closed but **silent at the UI level**: the client sees a closed
connection, not an explanation. Two things follow, both of which an operator
must know:

- a broker that answers nothing at all usually means a wrong `--expected-uid`,
  and `authorisation` is the literal `command_peer_rejected` line in the audit
  log, not an error message;
- the daemon is legitimately reachable by *every* process of that UID. A
  same-UID peer check is a UID proof, **not isolation**. See §6.

Pinned by `test_fix_a_real_but_wrong_uid_starts_and_then_denies_every_peer`.

## 5. Sockets and the secret are separate guards

Leaving the UID wrong is not the only way to get a dead broker, and the three
guards fail differently on purpose:

| Missing / wrong | Result | When |
| --- | --- | --- |
| `--expected-uid` absent or non-integer | exit 2 before any socket bind | argparse |
| `--expected-uid` present but a string like the placeholder | exit 2, same | argparse |
| `--expected-uid` numeric but wrong | starts; every peer closed and audited | first connection |
| `CELINA_BROKER_UI_SECRET` absent or <32 bytes | exit 2, "launcher-issued UI secret missing" | startup |
| audit log unwritable | `DaemonError`, refuses to start | startup |

## 6. What `--expected-uid` does NOT prove — say it plainly

`SO_PEERCRED` proves the peer's UID and nothing else. It does not prove intent,
it does not distinguish the assistant from the approval UI from any other process
the user runs, and it is not a sandbox. The broker's own docstring says this
("SO_PEERCRED proves UID, not intent"), and PR #138 does not change it.

The separation that actually matters in this design is structural rather than
UID-based: only the trusted UI channel can mint a grant, the command channel can
only spend a grant it requested, grants are bound to the requesting connection,
and they die when either peer goes away. Those are enforced in-process and do
not depend on the UID check.

## 7. Not verified

- systemd parsing and execution of the unit on a target host (no systemd in the
  authoring sandbox).
- `SO_PEERCRED` behaviour across two distinct UIDs (the sandbox has one UID);
  the wrong-UID test uses a numeric mismatch, which exercises the comparison but
  not a genuinely different process identity.
- The behaviour of `Restart=on-failure` with exit status 2 under a real user
  manager.
