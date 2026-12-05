# Gate 4.7 — approval broker host verification checklist

**Scope:** steps the *owner* runs on a target Ubuntu/Linux desktop. Nothing in
this checklist has been executed in the build sandbox; that is the point of it.
Every item is phrased so a result is either a pasted command output or a plain
"no". Do not record "looks fine".

**Why this exists:** unit tests use a `socketpair` and injected credentials. They
prove protocol logic, not isolation. Per `GATE47_APPROVAL_SECURITY_DESIGN.md`,
passing tests are scoped evidence, never proof against a compromised host.

Fill in the header, run top to bottom, and stop at the first failure.

```
Host:                      ______________________
Ubuntu version (lsb_release -ds):  ______________________
Kernel (uname -r):         ______________________
Date:                      ______________________
Operator:                  ______________________
Commit under test:         ______________________
Verdict:                   PASS / FAIL / INCOMPLETE
```

---

## 0. Preconditions

| # | Check | Command | Pass looks like |
|---|---|---|---|
| 0.1 | Working tree matches the audited commit | `git rev-parse HEAD` | equals the commit under test |
| 0.2 | Protected files untouched | `cd macubuntu && sha256sum features/celina/celina_pkg/{approval,config,evidence,landlock_policy,net_policy}.py features/celina/celina_pkg/connectors/base.py` | all six match `selfimprove/protected_hashes.json` |
| 0.3 | Broker is **not** enabled | `systemctl --user is-enabled celina-approval-broker.service` | non-zero exit / `disabled` or "No such file" — the unit ships with no `[Install]` |
| 0.4 | Broker is **not** running | `systemctl --user is-active celina-approval-broker.service` | `inactive` |

**A FAIL at 0.3 or 0.4 means stop.** This checklist is for verifying a
*deliberately started, hand-configured* broker, not for accepting a host where it
somehow auto-started.

---

## 1. Deployment identity (D6) — the prerequisite for any isolation claim

This is the step that makes the `SO_PEERCRED` check mean anything. If the broker
runs as the session user, §2's UID check compares an identity to itself.

| # | Check | Command | Pass looks like |
|---|---|---|---|
| 1.1 | Dedicated broker user exists | `getent passwd celina-approval` | one line, `/usr/sbin/nologin`, no shell |
| 1.2 | Broker user is **not** in the session user's groups | `id celina-approval` | does not list the session user's primary group |
| 1.3 | Assistant **cannot** read the UI secret | as the session user: `cat ~/.config/celina/approval-broker.env` | permission denied **for the assistant's uid**, readable only by the UI's uid |
| 1.4 | Socket directory ownership | `ls -ld /run/celina-approval` (or the configured path) | owner `celina-approval`, mode `0750`, **not** `/tmp`, not group/world writable |
| 1.5 | Sockets are not symlinks | `lstat` via `python3 -c 'import os,sys; print(os.path.islink(sys.argv[1]))' <sock>` | `False` |
| 1.6 | Session user **cannot** connect to the UI socket | as session user: `python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1])' <ui-sock>` | `PermissionError` |

**1.3 and 1.6 are the load-bearing items.** If the assistant can read the UI
secret or connect to the UI channel, a same-user process can forge consent and
the design is not met, regardless of everything else passing.

---

## 2. `SO_PEERCRED` actually separates the parties

Under the single-UID deployment this is vacuous; run it only after §1 passes.

| # | Check | Command | Pass looks like |
|---|---|---|---|
| 2.1 | Peer UID reported for a broker connection | `python3` one-liner: connect, then `getsockopt(SOL_SOCKET, SO_PEERCRED, 12)` and unpack `(pid, uid, gid)` | uid == `celina-approval`'s uid |
| 2.2 | A different UID is rejected | connect from a second test user | connection refused/closed, audited |
| 2.3 | Same-UID **non-UI** process is rejected on the UI channel | from the session user (≠ UI uid): connect to UI socket | permission denied (see 1.6) |
| 2.4 | Decoy socket is refused by the client | bind a look-alike path first, then run the client | client refuses: symlink/owner/mode/MAC check fails |

Record the raw tuple from 2.1 — do not paraphrase it.

---

## 3. Challenge–response (client authenticates the broker)

| # | Check | Pass looks like |
|---|---|---|
| 3.1 | Client rejects a broker that cannot produce the MAC | a stand-in server on the same path returns `False` |
| 3.2 | Client rejects a replayed nonce/response | stale MAC rejected |
| 3.3 | Client rejects a socket whose parent is group/world-writable | `False` |
| 3.4 | No caching: two calls in a row both hit the socket | observed twice in a trace |

---

## 4. Approval flow (the human path)

| # | Check | Pass looks like |
|---|---|---|
| 4.1 | UI displays the **complete** canonical payload and full SHA-256 | scroll through; nothing ellipsized; hash matches §5.1 |
| 4.2 | Approving a request dispatches **exactly** the displayed arguments | compare executed args to displayed bytes |
| 4.3 | Denying dispatches nothing | adapter not invoked |
| 4.4 | A response for request A cannot resolve request B | B stays pending/denied |
| 4.5 | UI close/crash mid-prompt revokes pending grants | pending → denied; audit shows revocation |
| 4.6 | Duplicate approval of the same request is rejected | second attempt denied |

---

## 5. Grants: binding, replay, expiry

| # | Check | Pass looks like |
|---|---|---|
| 5.1 | Payload hash equals `sha256(canonical_json)` | compute independently |
| 5.2 | Replaying a consumed grant | denied |
| 5.3 | Expired grant (sleep past TTL, then execute) | denied |
| 5.4 | Mutate one argument after approval, then execute | denied |
| 5.5 | Forged handle (construct object with matching fields) | denied — the store, not the object, decides |
| 5.6 | Broker restart invalidates memory-only grants | old handle denied |

---

## 6. Audit log

| # | Check | Pass looks like |
|---|---|---|
| 6.1 | File mode 0600, owner-only | `stat -c '%a %U' <audit.jsonl>` → `600` broker uid |
| 6.2 | Hash chain intact | recompute; each record links to the previous |
| 6.3 | Audit append failure fails the operation closed | make the log immutable, retry; operation denies |
| 6.4 | No secrets in the log | grep for token/key/secret values → none |

---

## 7. Zero-actions default (deny-all)

| # | Check | Pass looks like |
|---|---|---|
| 7.1 | Fresh deployment registers **zero** actions | `health` → `"actions": 0` |
| 7.2 | Every request denies with zero actions | deny, no execution, audited |

---

## 8. Negative controls — confirm the harness can actually fail

A green run is worthless if the test cannot go red. Two of these must be run and
must fail:

| # | Check | Expected (deliberately broken) |
|---|---|---|
| 8.1 | Start the broker as the **session** user instead of `celina-approval` | §2.1 must not report the broker uid; the isolation claim is void |
| 8.2 | Make the UI secret world-readable | §1.3 must fail (assistant can read it) → overall FAIL |

Record that these failed as expected. If 8.1 or 8.2 *passes*, the checks are not
testing what they claim and the whole checklist is invalid.

---

## 9. Sign-off

| Verdict | Meaning |
|---|---|
| **PASS** | §0–§8 all as specified, including the two negative controls failing |
| **FAIL** | any check not as specified — quote which |
| **INCOMPLETE** | any step not run — this is the honest default and is **not** a pass |

Per the design document, absence of a completed checklist means sensitive
actions stay disabled. A PASS covers `SO_PEERCRED`-and-confined-UI isolation;
it still does **not** claim protection against a compromised host, OS,
compositor, or a root attacker with equivalent desktop/input rights.

---

## 10. Not covered by this checklist

- Hostile kernel / compromised OS.
- A human approving without understanding — the UI proves display, not comprehension.
- Adapter side effects escaping the registered action (trusted host code).
- Network-layer replay beyond frame sanity.
- GPU/model behaviour; `llama-server` sleep semantics are a separate document.
