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

**One flow, two halves. The installer tool does the substitution; the owner
supplies the UID and the decision to enable.**

This section was reconciled with Agent 2's `tools/install_broker_unit.py` (PR
#140) after the first revision of this document said the owner edits the unit by
hand. That was wrong as a description of the intended end state: #140 exists
precisely so nobody hand-edits a unit. §2.1 states the flow; §2.2 describes the
manual fallback, which remains valid but is no longer the recommended path.

### 2.1 The flow (recommended): `tools/install_broker_unit.py`

```
tools/install_broker_unit.py [--uid N] [--dest-dir DIR] [--enable] [--dry-run]
```

| Step | Who | What |
| --- | --- | --- |
| 1 | owner | installs Celina normally; the broker unit is not part of that install |
| 2 | owner | creates `~/.config/celina/approval-broker.env`, mode 0600, with `CELINA_BROKER_UI_SECRET` |
| 3 | owner | decides whether this host dispatches any trusted actions (default: zero, authorises nothing) |
| 4 | **owner** | supplies the session UID: `--uid`, else `$CELINA_SESSION_UID`. **Neither set ⇒ the tool refuses, exit 2.** |
| 5 | **tool** | renders the installed copy, substituting `SUBSTITUTE_SESSION_UID`; refuses if the placeholder survives or `--expected-uid` is not numeric |
| 6 | **tool** | with `--enable`, runs `systemctl --user enable --now` **only after** a placeholder-free copy is written |
| 7 | owner | hands the same secret to the trusted UI process out of band — never to the router |

Two properties of that tool are load-bearing and must stay true:

- **It never edits the shipped unit.** It renders a copy under the destination
  directory. The repository keeps the literal placeholder, so the default-off
  guarantee is visible in the tree rather than hidden behind an install step.
- **It refuses without an explicit UID.** The real UID comes from `--uid`, else
  `$CELINA_SESSION_UID`, and from nowhere else; unset, empty, non-numeric or the
  literal placeholder all raise `InstallRefused` (exit 2) before anything is
  written. There is no `os.getuid()` fallback in code or docstring: a fallback
  to the invoker's own UID is exactly the "compare callers against themselves"
  failure this design removed from the daemon, and an installer that silently
  chooses the UID defeats the point of making it explicit.

  *History:* the first revision of this section reported the opposite — that the
  docstring claimed a third `os.getuid()` fallback which the code lacked. That
  was true of #140 when it was reviewed and is no longer true after merge; the
  docstring now states the no-fallback rule explicitly. Recorded so the finding
  is not re-raised against merged code.

### 2.2 The manual fallback (no installer tool present)

If the tool is unavailable on a host, the owner may still do steps 4–6 by hand:
`id -u` for the UID, edit the installed copy of the unit, replace
`SUBSTITUTE_SESSION_UID`, then `daemon-reload` and `enable --now`. The daemon's
own guards behave identically either way — see §3 — so a mistake is caught by
the daemon, not by the editing method.

### 2.3 Was an incompatibility between #138 and #140; now a red `main`

Both PRs are merged, #140 at `11:36:54Z` and #138 at `11:37:11Z` — #140 first,
#138 seventeen seconds later. **`main` is red because of that order**, and it is
red in exactly the way this section used to predict.

What the old text said, and what is now true:

| Claim when #138 was open | State on `main` at `f358166` |
| --- | --- |
| `render_unit()` takes the first token after the first `--expected-uid`, so #138's comment block yields `is` | **Fixed** — `_exec_start_value()` now skips `#` lines and joins `\` continuations, and reads only a real `ExecStart=`. It renders #138's shipped unit correctly. |
| `test_repo_unit_has_no_placeholder_to_substitute` asserts the placeholder is **absent** from the shipped unit | **Still there, unchanged** — line 149, still commented *"placeholder arrives with PR #138"*. It is the one test in `test_broker_unit_install.py` that fails: `assert 'SUBSTITUTE_SESSION_UID' not in shipped`. The other 12 pass. |

So the tool learned to read the merged unit and the test never learned the
placeholder now exists. The test encodes #140's pre-merge assumption: *on current
main the shipped unit carries no placeholder*. After #138 that assumption is
false, and the assertion is the only thing that enforces it.

**Consequence:** `macubuntu/tests/test_broker_unit_install.py` is red on `main`,
which fails the `macubuntu test suite` job and, through the same file, the
`lint-and-security-tests` job of `.github/workflows/ci.yml`. Both were green on
#140's own head (`15184e5`) and on #138's head (`b31a95d`), and red on the merge
`f358166` — a semantic conflict no per-branch run could have seen.

**The fix is not in this document's gift.** It belongs to whoever owns the
installer now: the assertion should become "the shipped unit carries the
placeholder, and `render_unit` binds it", which is what the two lines after it
already test. **Not fixed here** — `tools/install_broker_unit.py` and its test
belong to Agent 2's PR, and a doc-only change must not carry a test edit.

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

Automation **may** substitute this value, but only from a UID the owner states
explicitly — `tools/install_broker_unit.py` (§2.1) does exactly that and refuses
without `--uid` or `$CELINA_SESSION_UID`. What must never happen is a tool
*choosing* the UID on the owner's behalf, from `os.getuid()` or anywhere else:

**Current behavior (factual sync to `0f676a1`/`c46ed87`):** `--expected-uid` is `required=True` in `approval_broker_daemon.py` argparse and `DaemonError` if `None` (no fallback); every `ApprovalToken` grant is **connection-bound** via `SO_PEERCRED` UID check (`approval_broker_daemon.py` compares peer UID against `expected_uid` and closes mismatches); `revoke-all` is present as `revoke_all()` on the broker (and UI-reachable, not from command channel — see `test_gate47_session_binding_and_revoke_all.py` 30 tests); broker `availability` ( `_trusted_issuer_available()` ) remains **`False`** — no trusted issuer is wired in production, so Tier-2 actuation stays **fail-closed** pending Owner Decision **D6** (separate-identity broker client Phase 2). This matches `approval_broker.py` on `0f676a1`/`c46ed87` (verified `grep -n _trusted_issuer_available` → `return False`).
knowing which UID is the trust boundary is a deployment decision, not a build
step, so the value is supplied, never inferred.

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
- The §2.3 test failure was reproduced on Debian 12 / Python 3.11, not under the
  CI runner's Python 3.12. The assertion is a plain `not in` on text and cannot
  be interpreter-dependent, but the claim "this is what CI is tripping on" rests
  on matching the failure to the only red test in that file, not on reading CI's
  own traceback — the job log is not retrievable from this sandbox.
