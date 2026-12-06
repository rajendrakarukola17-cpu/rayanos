# Agent 3 (Security Core & Approval Broker) — Gate 4.7 approval design

**Status: PROPOSED — NOT APPROVED. No behaviour change is included in this
document or the commit that adds it.**

Baseline: `main` @ `f8c724b`. Branch `arena/aec2c88e-rayanos`.

The brief named `792feb9` as the audit baseline; `main` has since advanced to
`f8c724b` (the merge of PR #117, whose first parent is `792feb9`). Both are on
one intact history:

```
$ git log -3 --format='%h %p %s' origin/main
f8c724b 792feb9 0af20dd Merge pull request #117 from .../arena/024b1175-rayanos
792feb9 15f02e4 5309bf3 Merge pull request #120 from .../arena/f1b18ffe-rayanos
```

**Correction of an earlier claim in this document.** An earlier revision of this
file said `main` had been "rebuilt as an orphan commit" and that `792feb9` was
garbage collected because `git cat-file -t 792feb9` failed. **That was wrong.**
The sandbox checkout is a **shallow clone** (`git rev-parse
--is-shallow-repository` → `true`, `.git/shallow` present), so the older commits
were simply never downloaded. `git fetch --depth=50 origin main` makes
`792feb9` reachable again and `git rev-list --count origin/main` goes from 1 to
354. The "orphan" history and the failed `cat-file` were both artifacts of
shallowness, not facts about the repository. Every finding was still
re-reproduced against `f8c724b` (a superset of the baseline), so the findings
stand; only the explanation was wrong, and it is corrected here rather than
quietly deleted.
Predecessor document: [`GATE47_APPROVAL_SECURITY_DESIGN.md`](GATE47_APPROVAL_SECURITY_DESIGN.md) —
that document stands; this one is the Agent 3 implementation plan against *current*
code, with the gaps measured rather than asserted.

---

## 0. What this document decides

`GATE47_APPROVAL_SECURITY_DESIGN.md` §6 lists three outstanding decisions. This
document records the owner's answers to five of them (§7) and adds **D6**, which
is open and now blocking.

Three findings shape the plan:

1. **The gate 4.7 mechanism largely exists and is tested** (83 tests). The gap is
   not "build a broker".
2. **A same-UID peer check is not process isolation** (§1A). The broker
   authenticates both channels with a UID comparison, the command channel has no
   per-message authentication at all, and the client never authenticates the
   broker. This withdraws an earlier claim in this document that `SO_PEERCRED`
   established the boundary. Fixing it needs a **separate broker identity** (D6)
   before any isolation claim can be made.
3. One assumption in the predecessor document does not match the pinned vendor
   binary: llama-server has no `POST /sleep` (see §3).

---

## 1. Evidence: what already exists (verified, not assumed)

| Component | File | State |
| --- | --- | --- |
| Canonical payload + frozen hash | `approval_broker.py:129` `canonical_payload()` | present |
| Grant: one-use, argument-bound, principal+session bound, TTL | `approval_broker.py:152` `ApprovalBroker` | present |
| State machine `PENDING→APPROVED→CONSUMED` | `approval_broker.py:270` `accept_ui_response()` | present |
| Hash-chained append-only audit, `O_NOFOLLOW`, 0600, fail-closed | `approval_audit.py` | present |
| Frame codec, strict decode, bounded reads | `approval_transport.py` | present |
| Full-payload display validation (no truncation) | `approval_transport.py:64` `validate_card_for_display()` | present |
| Separate process, 0600 sockets, UI secret handshake | `approval_broker_daemon.py` | present |
| `SO_PEERCRED` UID check on both channels | `approval_broker_daemon.py:229,268` | present — **supplementary only, not isolation (see §1A)** |
| Command channel ops `health` / `request` / `execute` | `approval_broker_daemon.py:369` | present |
| Default-off systemd unit, no `[Install]`, zero registered actions | `system/systemd/celina-approval-broker.service` | present |
| Tests | 83 passing across 10 `test_gate47_*` files | verified |

Commands run at the baseline:

```
PATHS=features/celina pytest -q tests/test_gate47_broker_core.py \
  tests/test_gate47_broker_daemon.py tests/test_gate47_approval_transport.py \
  tests/test_gate47_approval_findings.py tests/test_gate47_cli_guard.py \
  tests/test_gate47_host_security.py tests/test_gate47_ui_approval_channel.py \
  tests/test_gate47_broker_channel_cancel.py tests/test_gate47_broker_policy_recheck.py \
  tests/test_gate47_semantic_binding.py
→ 83 passed in 1.91s
```

Protected-file integrity at the baseline — all six match their pins:

```
MATCH  features/celina/celina_pkg/approval.py
MATCH  features/celina/celina_pkg/config.py
MATCH  features/celina/celina_pkg/connectors/base.py
MATCH  features/celina/celina_pkg/evidence.py
MATCH  features/celina/celina_pkg/landlock_policy.py
MATCH  features/celina/celina_pkg/net_policy.py
```

---

## 1A. REVISION — separate broker identity (owner correction)

An earlier revision treated the broker's `SO_PEERCRED` UID check as the isolation
boundary. **That was wrong.** A UID check answers "is this the same user?", not
"is this the process I intended?". Under the current single-UID deployment it
compares an identity to itself. This section replaces that reasoning with a
design in which the check means something.

### The defect, measured in code

| Fact | Evidence |
|---|---|
| Both channels authenticate by UID comparison only | `approval_broker_daemon.py:229,268` → compare at `:233,272` |
| **Command channel has no per-message authentication** — dispatches `request`/`execute` on that UID check alone | `:384-387` |
| **Client never authenticates the broker** | `approval_transport.py:4,177` state outright that these helpers "do not authenticate a peer" |
| Broker defaults to the caller's own uid | `:191` `self.expected_uid = os.getuid() if expected_uid is None` |

So today a same-UID process can open the command socket and submit
`request`/`execute`; a same-UID process that learns the UI secret can impersonate
the trusted UI and **forgive** a pending request; and a decoy broker on the same
path would be accepted by any client, because no client checks.

### Bind-mode consequence that shapes the whole design

`_bind_private_socket` (`:126-146`) requires `st_uid == os.getuid()` and sets
mode **0600**. That is correct for a single-UID deployment, and it means:

> **If the broker runs as a separate user with the sockets at 0600, the session
> user cannot connect at all.** A separate identity therefore requires a
> deliberate channel redesign, not just a different `User=` in the unit file.

That is why the plan below changes the bind mode and the socket directory
together, and why "run the broker as another user" on its own would produce a
broker that authorizes nothing (fail-closed, but useless).

### Target design

**Identities.**

| Party | Identity | Holds |
|---|---|---|
| session user (`$UID`) | the desktop session | nothing security-critical |
| `celina-ui` | the trusted approval UI | the per-session UI secret |
| `celina-approval` | the broker | the issuer key, grant store, audit log |
| assistant process | session user | **neither** secret |

**Sockets — systemd socket activation is the primary anti-decoy control.**

A client-side `lstat`/owner/mode check is *detection*: it notices a decoy after
someone has already raced us for the path. The primary control must be
**prevention** — the listening sockets are created by the OS service manager, not
by a process that races for a name in a writable directory.

Provisioning is a **system** unit (systemd **system** manager), not a `--user`
unit. A user manager runs as the session user, so a same-UID process can stop,
replace, or reconfigure it; a system unit runs as root and its unit files are
root-owned.

```
# /etc/systemd/system/celina-approval-broker.socket
[Socket]
ListenStream=/run/celina-approval/cmd.sock
SocketMode=0660
SocketUser=celina-approval
SocketGroup=celina-approval-clients
DirectoryMode=0750
RemoveOnStop=yes
```

```
# /etc/systemd/system/celina-approval-broker.service
[Service]
User=celina-approval
Group=celina-approval
RuntimeDirectory=celina-approval
RuntimeDirectoryMode=0750
# Socket activation: the fds are inherited, the daemon never calls bind().
StandardInput=null
ExecStart=/usr/libexec/celina-approval-broker \
    --listen-fd 3 --ui-fd 4 \
    --expected-uid ${CELINA_EXPECTED_UID:?expected_uid must be set}
```

Properties that matter, and why:

- `SocketUser` / `SocketGroup` / `SocketMode` make the kernel create the inode
  with the right ownership and mode **before any unprivileged process runs**. The
  session user cannot create, replace, or pre-bind `cmd.sock`; the name is owned
  by root and handed over, so the decoy race has no window.
- `RuntimeDirectory=celina-approval` + `RuntimeDirectoryMode=0750` puts the
  directory under `/run` with root creating it. **Never `/tmp`.**
- The daemon receives listening fds and must not call `bind()`. This deletes the
  whole `_bind_private_socket` path (`approval_broker_daemon.py:126-146`) from the
  trusted path, including its `st_uid == os.getuid()` and `chmod 0600` steps that
  assumed a single-uid deployment.
- `RemoveOnStop=yes` avoids a stale socket inode being inherited by a restarted
  daemon — the "only remove the exact inode we created" requirement from the
  design document's §4.

| Channel | Mode | Members | Purpose |
|---|---|---|---|
| `cmd.sock` | `0660` group `celina-approval-clients` | assistant | `request` / `execute` / `health` |
| UI fd | inherited fd 4, **never a filesystem path** | broker + `celina-ui` only | approval decisions |

**The UI fd path.** The UI channel must never be reachable by the assistant. It is
delivered as an **inherited file descriptor**, not a socket in the filesystem:

1. The trusted launcher (a system unit, root-owned) creates a `socketpair(AF_UNIX,
   SOCK_STREAM | SOCK_CLOEXEC)`.
2. One end is passed to the broker as fd 4 via `ExecStart=... --ui-fd 4`.
3. The other end is passed to the UI process the same way, in the UI's own unit.
4. The assistant is not a party to that socketpair and holds no path to it, so
   there is no filename to guess, pre-bind, or `lstat`.

That is what removes the assistant's ability to answer its own approval requests.
`--ui-fd` **does not exist yet** — the daemon currently requires `--ui-socket`
(`:485`), a filesystem path. It must be *replaced* by `--ui-fd`, mandatory, with
the daemon refusing to start if the fd is absent or is not a connected `AF_UNIX`
socket. Keeping a `--ui-socket` fallback would preserve exactly the path the
assistant can reach, so there must be no fallback.

**`expected_uid` is mandatory.** Today `--expected-uid` defaults to `None`
(`:488`) and the constructor substitutes `os.getuid()` (`:191`), so the peer check
compares the caller's identity with itself — vacuous by construction, and it
silently "passes" on any single-uid host. The daemon must **refuse to start** when
`--expected-uid` is unset. There is no correct default: only the deployment knows
which uid the session user is. This is a one-line behaviour change with a
fail-closed direction (absent ⇒ refuse), but it is still a behaviour change and
therefore belongs to whichever owner authorizes the Phase 2 edit — it is not
something to slip in under a docs change.

**Provisioning — `sysusers.d`.**

```
# /usr/lib/sysusers.d/celina-approval.conf
u celina-approval - "Celina approval broker" /var/lib/celina-approval /usr/sbin/nologin
u celina-ui       - "Celina approval UI"     /var/lib/celina-ui       /usr/sbin/nologin
g celina-approval-clients - -
m celina-ui:celina-approval-clients
```

Both accounts are **system** accounts with `nologin` shells and no password. The
session user is added to `celina-approval-clients` by the installer
(`usermod -aG`), which is the only membership the assistant needs.

**Uninstall.** Remove in this order, and make each step idempotent:

1. `systemctl disable --now celina-approval-broker.socket celina-approval-broker.service`
2. remove `/etc/systemd/system/celina-approval-broker.{socket,service}` and
   `systemctl daemon-reload`
3. `usermod -rG celina-approval-clients <session-user>` — **drop the group
   membership**, do not leave a dormant grant of `cmd.sock` access behind
4. remove `/run/celina-approval` (should already be gone via `RemoveOnStop`)
5. `sysusers.d` removal + `systemd-sysusers` — note that deleting a **system**
   account is not automatic; it must be explicit, and any files it owns under
   `/var/lib/celina-approval` (audit log, grant store) must be purged or
   archived deliberately, because they are the security record.

**Group blast radius — state it plainly.** Membership in
`celina-approval-clients` grants the ability to **submit approval requests** on
`cmd.sock`. It does **not** grant the ability to approve them: approval requires
the UI fd, which group membership does not provide. That is the whole point of
splitting `cmd.sock` (group, assistant) from the UI fd (no path, UI only).

The residual risk is therefore **request forgery, not approval forgery** — a group
member can ask for confirmation of actions it was not asked to perform. The
practical consequence is prompt fatigue and social engineering ("approve this one
thing"), plus a denial-of-service surface if it floods the UI. Mitigations belong
to the UI: rate limiting, a bound on queued prompts, and showing the requesting
principal (the `uid:<peer uid>` the broker already derives) so a user can see that
a request did not come from their own action. The design must not claim that
group membership is harmless; it is bounded, not free.

**Authentication, all four directions.**

1. **broker ⇐ client.** Socket activation already proves the *name* is the
   kernel's. On top of that, `SO_PEERCRED` must report the session uid **and** the
   client must present a per-boot client token. SO_PEERCRED alone is insufficient
   (same-UID peers); the token distinguishes *this* assistant instance. Bound per
   connection and re-verified on reconnect so a crash cannot leave a stale grant
   reachable.

   **Token distribution channel.** 32 random bytes, generated by the launcher at
   broker start:

   - the launcher writes them to a `0600` file owned by the **session** user at a
     path fixed by configuration (not by the client), e.g.
     `$XDG_RUNTIME_DIR/celina/approval-client.token`;
   - `$XDG_RUNTIME_DIR` is a per-session tmpfs the assistant can read and no other
     user can, so a group member on another session cannot read this token;
   - the broker reads the same bytes at startup, keeps only an HMAC of them, and
     compares with `hmac.compare_digest`;
   - the file is removed on broker stop, and a new token is minted per boot, so a
     token captured from a previous boot is inert.

   The token is **not** the UI secret and must not be conflated with it: the
   client token proves "this is the assistant instance", the UI secret proves
   "this is the trusted UI". The assistant holds the former and never the latter.
2. **broker ⇐ UI.** The UI fd (above) is unguessable by construction — no
   filesystem name. Plus the existing `ui_hello` shared secret via
   `hmac.compare_digest` (`:299-303`), read from a `0600` file owned by
   `celina-ui`. The assistant must not be able to read it — this is D6.
3. **client ⇒ broker.** `SO_PEERCRED` on the connected socket must report
   `celina-approval`'s uid (not `os.getuid()`). Then a **challenge–response**:
   client sends a 32-byte nonce, broker replies `HMAC(k_broker, nonce)` where
   `k_broker` is broker-only and the client holds the verify half. A decoy broker
   cannot produce the MAC. A shared secret the client also holds would prove
   nothing about the server's identity, so it is not used here.
4. **client ⇒ UI.** The client never talks to the UI. Only the broker does.

### G1 — what a grant is bound to, exactly

A grant is bound to the **frozen canonical bytes**, not to a set of fields that
`execute` re-reads from the caller. `canonical_payload()` (`approval_broker.py:132`)
serializes a bounded, sorted, ASCII JSON object; the SHA-256 of those bytes is
stored in the `ApprovalCard` (`payload_hash`) and the bytes themselves are stored
alongside the grant handle (`approval_broker.py:319`):

```python
self._grants[handle] = (card.canonical_bytes, deadline, principal, session)
```

The bytes **must** contain all five of the following. Any one missing makes the
grant narrower than the approval the user was shown:

| Field | Must contain | Why it must be in the bytes |
| --- | --- | --- |
| **tool** | the action name as registered in `ActionSpec` | the approval is for *this* action, not a category |
| **target** | the host-derived target string, exactly as displayed | retargeting the same tool at a different object must not reuse an approval |
| **argument hash** | the digest over the complete argument object | arguments are what the user actually reads (`validate_card_for_display`, no truncation); an unbound argument can be swapped after approval |
| **principal** | the requesting identity the broker authenticated | an approval granted to one principal must not be spendable by another |
| **expiry** | the absolute deadline the grant dies at | a grant with no deadline in its own bytes can outlive the session that justified it |

**Current state, verified in code.** `canonical_payload()` today emits
`{version, tool, arguments, target, risk, scope}` — so **tool**, **target** and
the argument hash (the arguments themselves, from which the hash is taken) are
present. **principal** and **expiry** are *not* in the bytes; they are carried
beside them in the grant tuple and checked separately in `execute_checked`
(`principal` by comparison, `deadline` by `self._clock() < deadline`).

That works, but it is a weaker statement than "the grant binds five fields",
and the design must not overclaim. Two consequences:

- the **argument hash is not independent** of the argument bytes — it *is* those
  bytes. Binding both is deliberate (the hash is the audit-facing identifier,
  the bytes are what is re-checked), so they cannot diverge.
- because `principal` and `expiry` live outside the frozen bytes, an
  implementation that re-parsed `canonical_bytes` alone would lose them. Any
  Phase 2 change must keep the tuple shape or move them **into** the payload;
  dropping either is a downgrade.

**Required for Phase 2 (not implemented, D6-gated):** add `principal` and
`expiry` to the canonical object and bump `"version": 1` → `2`, so the binding is
self-contained and a grant whose bytes are valid cannot be evaluated without
both. Until then the design says plainly: **three of five fields are in the
frozen bytes, two are adjacent to them.**

**Client-side checks become defence in depth, not the primary control.** With
socket activation, a decoy on `cmd.sock` cannot exist while the real one is up.
The client should still `lstat` (never `stat`) the path, reject symlinks, require
parent dir owner == `celina-approval` with mode `0750`, and require the socket's
group to be `celina-approval-clients` — because defence in depth catches a
misconfigured or partially-uninstalled deployment, where the systemd socket is
absent and something else has taken the name. These checks are no longer asked to
carry the security argument on their own, and the design should not claim they do.

### How a same-user process is stopped from forging approval

| Attempt | Stopped by |
|---|---|
| open `cmd.sock`, send `request`/`execute` | SO_PEERCRED + per-boot client token (1) |
| read the UI secret and impersonate the UI | secret is `0600 celina-ui`; UI channel is an unguessable socketpair (2) |
| bind a decoy socket first | client `lstat` + owner/mode checks + keyed challenge–response (3) |
| replay a consumed grant | one-use grants, monotonic expiry, no cross-session reuse (already implemented) |
| mutate approved arguments | canonical bytes + frozen SHA-256 (already implemented) |
| have the model mint a grant | grants exist only inside the broker; a Python object is not a grant (already implemented) |
| persist a grant across a broker restart | memory-only state, invalidated on restart (already implemented) |

### G2 — revocation is a REQUIREMENT, and today it does not cover the client

**Requirement.** A grant must be bound to the **command client's authenticated
session** and must **die when that client disconnects**. A sessionless grant is
**denied in production**. Revocation must also be effective *before any further
execution*, not merely at the next TTL boundary.

**What exists today.** `_ApprovalSession` (`approval_broker.py:53`) carries a
`revoked` flag, `revoke_session()` (`:331`) drops every unspent grant for that
session, and `_session_live_locked()` (`:209`) revokes on a dead peer **or on any
exception** from the liveness probe — fail-closed on uncertainty.

**The gap, with the code path.** The session that gets revoked on disconnect is
the **UI's** session, not the requester's:

| Step | Evidence |
| --- | --- |
| The only `_new_session(...)` call in the daemon is on the UI path | `approval_broker_daemon.py:284` |
| The daemon revokes *that* session when the UI connection closes | `approval_broker_daemon.py:342`, after `self._ui_session = None` (`:335`) |
| The command path calls `execute_checked(...)` with **no session** | `approval_broker_daemon.py:465` |
| `execute_checked` therefore passes `session=None` into the liveness check | `approval_broker.py:351-353` |
| And `session is None` returns **True** — treated as live | `approval_broker.py:211-213`: `# Unbound legacy prototype calls have no channel liveness guarantee.` |

So: **an approved grant outlives the assistant's disconnect.** The session bound
into the grant tuple at `:319` is the UI's session, which stays live while the UI
is connected. If the assistant that requested the action exits, its grant remains
inside the broker until `deadline`. Default TTL is 60 s, capped at 300 s
(`:167`, `if not math.isfinite(ttl) or not 0 < ttl <= 300`).

Severity, stated honestly: this is **not** an authorization bypass today. The
assistant holds only an opaque handle and no channel to use it after it exits; a
*new* process cannot read the old handle from anywhere. The residual is a grant
that remains **valid inside the broker with no responsible session**, for up to
300 s, which becomes reachable the moment any reuse or restart path is added. It
is exactly the window the design says it closes, so it must not be claimed as
closed.

**Required for Phase 2.** Give the **command client** its own session, bound to
its connection, and pass it on the execute path:

1. on `cmd.sock` accept, `session_req = broker._new_session(lambda: _cmd_peer_alive(conn))`;
2. bind **that** session into the grant instead of the UI session, so the grant's
   liveness follows the requester;
3. pass it at `_handle_execute` → `execute_checked(..., session=session_req)`;
4. make `session=None` **deny** in production (a `strict_sessions` flag defaulting
   to on), so the legacy prototype path cannot be reached in a deployed broker;
5. keep the UI-session revocation as well — both must die.

**The gap demonstrated, not just described.** Run against `main` @ `27b9254`
with the real `ApprovalBroker` and the daemon's execute shape (no session):

```
create_request(principal="session-user")            # no session, as :403 does
ui_session = broker._new_session(lambda: True)
grant = accept_ui_response(..., session=ui_session)  # approval

execute_checked(grant, bytes, principal=...)         # as :465 does, no session
  -> dispatched=True   value='EXECUTED'              <-- the gap

revoke_session(ui_session); execute second grant
  -> dispatched=False                                <-- revocation does work
```

So the mechanism is real, and it covers the wrong party. A grant is spendable
while **no requester connection exists**, and is correctly killed only when the
**UI** goes away.

**Test plan that proves the current gap (each must fail first).**

| # | Test | Expected today | Expected after |
| --- | --- | --- | --- |
| 1 | request, approve, then **close the command socket**, then execute the grant | **succeeds** (the gap) | `dispatched: False` |
| 2 | same, with TTL 300 s and a 1 s pause | **succeeds** — proves the window is TTL-bound, not immediate | denial |
| 3 | call `execute_checked` with `session=None` under `strict_sessions` | succeeds by today's `:211` | `DispatchOutcome(False)`, audited `sessionless_denied` |
| 4 | grant minted, then `revoke_session(cmd_session)`, then execute | grant already detached from the requester, so revoking the UI session does nothing | denial |
| 5 | liveness probe raises | revoke (already correct) | unchanged — regression guard |
| 6 | UI disconnect with an outstanding grant | revoked (already correct) | unchanged — regression guard |

Tests 1–4 must be **seen to fail** before the fix, and the failure must be a
*successful dispatch*, not an exception — otherwise the test proves nothing.

### G3 — revoke-all, reachable from the trusted UI, audited, immediate

**Requirement.** The owner needs a single action that invalidates **every**
outstanding grant and pending request, reachable **only from the trusted UI**
(never from `cmd.sock`), that is **audited**, and that takes effect **before any
further execution**.

Today there is no revoke-all path: `revoke_session()` is per-session, and the
only whole-broker reset is a process restart. Because broker state is memory-only,
a restart does drop every grant — but that also drops the audit context and the
UI connection, so it is not a substitute for a deliberate action.

**Design.**

- UI channel gains one message, `revoke_all` (same authenticated UI connection
  that carries `approval_decision`; no new channel, no new path).
- Broker handler, entirely under `self._lock`: **revoke first, then audit.**

  ```
  with self._lock:
      self._pending.clear()
      self._grants.clear()
      for session in self._sessions:      # every live session
          session.revoked = True
      audited = self._audit("revoke_all", ...)   # failure does NOT undo the above
  reply ok = audited, revoked = True
  ```

- **Revocation takes priority over logging. This reverses the ordering above.**
  An earlier revision of this section said "if the audit write fails, the handler
  must not clear state", copying the `request_created` discipline. **That was
  wrong and is withdrawn.** It would let a failing audit sink leave every
  outstanding grant usable — a revoke the owner asked for that silently does
  nothing, which is the worst possible failure for a stop button. The correct
  rule:

  > If auditing fails, the revocation **still applies**, and the failure is
  > **surfaced**: `ok: false` with `audited: false`, so the UI tells the owner
  > the action took effect but was not recorded.

  The asymmetry is principled, not a convenience: for `request_created` an
  unrecordable action must not happen; for a **revocation** an unrecordable
  action must still happen, because the alternative is leaving live authority
  alive. Logging is best-effort; revocation is not.

- **Effective before any further execution**, mechanically: both the clear and
  the audit happen while holding `self._lock`, and `execute_checked` re-checks
  liveness **inside that same lock** (`:398-403`). A revoke holding the lock
  cannot interleave with an execute, so any execute that has not yet taken the
  lock must observe `revoked`/empty grants. Any execute that already holds the
  lock completes first — that is a race decided in the executor's favour and is
  stated below rather than papered over.
- **The audit-sink failure must not be swallowed.** `_audit` returning `False`
  today is a normal code path; for `revoke_all` the return must propagate to the
  reply *and* to a second, independently durable signal (broker stderr/exit
  status), because the audit log is precisely what failed.
- **Immediacy**: an execute already past the lock and inside an adapter cannot be
  stopped. Say so — `execute_checked`'s own docstring (`:356-358`) states an
  adapter exception may already have had effects. Revoke-all is effective for
  everything not yet dispatched.
- The assistant never sees `revoke_all`: it is UI-only, so a compromised
  assistant cannot clear its own pending queue to escape review, and cannot
  un-revoke anything.

**Test plan (each must fail first).**

| # | Test | Expected |
| --- | --- | --- |
| 1 | three pending requests, `revoke_all`, each answered after | every decision denies |
| 2 | minted grant, `revoke_all`, then execute | `dispatched: False` |
| 3 | `revoke_all` sent on `cmd.sock` | refused: unknown op / protocol error |
| 4 | `revoke_all` with the audit sink failing | **revocation still applies** — nothing executes afterwards — and the reply is `ok: false`, `audited: false` (revocation outranks logging) |
| 5 | `revoke_all` concurrent with an execute already holding the lock | execute either completes or denies; never a partial state |
| 6 | after `revoke_all`, audit chain still verifies (`approval_audit` hash chain) | verifies |

### G4 — implementation status: all four directions NOT IMPLEMENTED

Everything in the four numbered directions above is **design**. On `main` @ `27b9254` none of
it exists. Each row names what is missing, the evidence, and the **failure
behaviour the implementation must have** if it is absent or fails — because a
missing control that fails *open* is worse than no design at all.

| # | Direction | Status | Evidence on `27b9254` | Required failure behaviour |
| --- | --- | --- | --- | --- |
| 1 | broker ⇐ client (`SO_PEERCRED` + per-boot client token) | **NOT IMPLEMENTED** | no token code: no `approval-client.token` reader, no `hmac` use on the command path; `--expected-uid` defaults to `None` (`approval_broker_daemon.py:488`), and the constructor substitutes `os.getuid()` (`:191`), so the uid check compares the caller to itself | token absent / unreadable / mismatched ⇒ **close the connection before reading a frame**, audit `client_token_rejected`, never dispatch. `--expected-uid` unset ⇒ **refuse to start** (exit non-zero), not "default to mine" |
| 2 | broker ⇐ UI (`socketpair` fd + `ui_hello` secret) | **PARTIALLY IMPLEMENTED** — the `ui_hello` secret check exists (`:299-303`, `hmac.compare_digest`); the **fd path does not**: `--ui-socket` is `required=True` (`:485`) and there is no `--ui-fd` | with a filesystem UI socket, any process that can read the UI secret can impersonate the UI, and the path is reachable by whoever can open it | fd absent / not a connected `AF_UNIX` socket ⇒ **refuse to start**. Secret mismatch ⇒ close the channel, audit, accept **only one** concurrent UI (already enforced). No `--ui-socket` fallback — a fallback re-opens exactly the path this closes |
| 3 | client ⇒ broker (`SO_PEERCRED` = `celina-approval` uid + nonce/HMAC challenge–response) | **NOT IMPLEMENTED** | `approval_transport.py:4` states the helpers "do not authenticate a peer"; no nonce or challenge code exists; the client never verifies the server, so a **decoy broker on the same path is accepted** | peer uid ≠ configured `celina-approval` uid ⇒ abort without sending the request. MAC mismatch ⇒ abort, mark broker unavailable. **Any doubt ⇒ `approval_broker_available()` stays `False`** — never a cached `True` |
| 4 | client ⇒ UI (none) | **BY DESIGN, holds** | the client has no UI path to misuse | if any code path lets the requester reach the UI channel, that is a **defect**, not a feature: it would let the assistant answer its own request |

Additional items in the same status:

| Item | Status | Failure behaviour |
| --- | --- | --- |
| socket activation (`ListenStream`, `SocketUser/Group/Mode`, `RuntimeDirectory`, `RemoveOnStop`) | **NOT IMPLEMENTED** — the shipped unit is a `--user` unit with `--command-socket`/`--ui-socket` paths and no `[Install]` | `--listen-fd` absent ⇒ refuse to start. The daemon must **not** fall back to `bind()` — that restores `_bind_private_socket` (`:126-146`), the `0600` + `st_uid == os.getuid()` model that a separate uid cannot cross |
| separate `celina-approval` / `celina-ui` accounts, `celina-approval-clients` group | **NOT IMPLEMENTED** — no `sysusers.d` file ships; see the provisioning block above | group missing ⇒ `cmd.sock` unopenable ⇒ client reports unavailable ⇒ Tier-2 denies. That is the correct direction |
| `approval_broker_available()` gating | **DELIBERATELY `False`** (`approval.py:50-58`) | stays `False` until directions 1–3 exist **and** are independently verified. This is D1=(b), not an oversight |

**So the honest one-line status is:** the design is complete; the isolation is
**zero** of four directions implemented, and the separate-identity prerequisite
(D6) is unbuilt. Any claim that Gate 4.7 provides process isolation today is
false, and this document must not be read as making one.

### Protected-file edits required to implement G1–G4

`approval.py` is protected. **I have not edited it, and do not propose to without
the owner's explicit approval.** Authorization stays `False`. Each edit below
needs the owner's sign-off, and the manifest must be regenerated **once**, by the
owner, **after** the code lands — never to make a check pass.

| # | File | Protected | Exact edit | Serves |
| --- | --- | --- | --- | --- |
| 1 | `celina_pkg/approval.py` | **YES** | `approval_broker_available()` stops returning a literal `False` and instead returns the result of the §6 five-condition handshake; the literal `False` remains the initial value and the fallback on any exception | G4-1/2/3 |
| 2 | `celina_pkg/approval.py` | **YES** | `_trusted_issuer_available()` likewise gated on direction 3 (verified `celina-approval` peer + MAC), not on a callback returning True | G4-3 |
| 3 | `celina_pkg/approval.py` | **YES** | add the client-token read (`$XDG_RUNTIME_DIR/celina/approval-client.token`, `0600`, `hmac.compare_digest`) and the broker-uid `SO_PEERCRED` check | G4-1, G4-3 |
| 4 | `celina_pkg/approval.py` | **YES** | call the new `revoke_all` path from the UI client and treat a revoke-ack failure as broker-unavailable | G3 |
| 5 | `celina_pkg/config.py` | **YES** | only if the token path or `CELINA_APPROVAL_BROKER_ENABLED` becomes configuration rather than a fixed path; not needed otherwise | G4 |
| 6 | protected hash manifest | **YES (generated)** | regenerate once, after 1–5, owner-approved | — |
| 7 | `celina_pkg/approval_broker.py` | no | move `principal` + `expiry` **into** `canonical_payload()` and bump `version` 1→2 | **G1** |
| 8 | `celina_pkg/approval_broker.py` | no | give the command client a `_new_session(...)`, bind it into the grant, deny `session=None` under `strict_sessions` | **G2** |
| 9 | `celina_pkg/approval_broker.py` | no | `revoke_all()`: lock, clear pending+grants, revoke all sessions, audit-then-return; audit failure ⇒ no clear | **G3** |
| 10 | `celina_pkg/approval_broker_daemon.py` | no | `--listen-fd`, `--ui-fd` (replace `--ui-socket`, no fallback), mandatory `--expected-uid`; delete `_bind_private_socket` from the trusted path; `revoke_all` handler on the UI channel only | G2/G3/G4 |
| 11 | `celina_pkg/approval_transport.py` | no | client-side challenge–response + uid check; refuse rather than proceed on mismatch | G4-3 |
| 12 | `system/systemd/celina-approval-broker.{socket,service}` + `sysusers.d` + uninstall | no | the §1A system unit and socket unit | G4 |
| 13 | `celina_pkg/landlock_policy.py` | **YES** | **no change required** — recorded explicitly so nobody edits it "for symmetry"; the child-env grant already uses `extra=` | — |

### What this still does NOT close (say it plainly)

- A process running as **`celina-ui`** can forge consent. That is the trusted
  party; confining it further is not in scope.
- A same-user process that can **ptrace or inject into the assistant** can use
  the assistant's token to *request* — but not to approve, because it still
  cannot reach the UI channel. Request forgery without approval forgery is a
  denial-of-service surface, not an authorization bypass.
- A **root** attacker, or one with the owner's password, is outside every
  boundary here.
- The broker's own confinement (seccomp, namespaces, read-only FS) remains
  deployment work; the unit file sets what a *user* manager permits and the
  daemon is unconfined beyond that.
- **A grant approved for the assistant survives the assistant's disconnect**
  (G2). It cannot be used — the requester holds an opaque handle and no channel —
  but it stays valid inside the broker for up to the TTL (cap 300 s) with no
  responsible session to revoke. Closing this requires binding the grant to the
  **command client's** session, which does not exist yet.
- **There is no owner-visible revoke-all today** (G3). The only whole-broker reset
  is a restart, which also discards the audit context.
- **None of the four authentication directions is implemented** (G4). So the
  statement "a same-user process cannot forge approval" describes the **target**,
  not the current build: today a same-UID process can still submit `request`/
  `execute` on `cmd.sock`, because the only check is a uid comparison against
  itself.

### Consequences for the plan

- D1=(b) stands and is reinforced: **no client that flips availability may ship
  before check (3) exists**, because a client that cannot authenticate the broker
  is worse than no client.
- The **separate system UID is a prerequisite** for any isolation claim (D6).
  Without it, checks (1)–(3) collapse into the UID comparison this revision
  rejects.
- The UI socket **cannot** be a `0600` filesystem socket reachable by both
  `celina-ui` and the broker unless they share a uid; a launcher-created
  socketpair is the mechanism that fits.
- `expected_uid` must stop defaulting to `os.getuid()` (`:191`); defaulting to
  the caller's own uid makes the deployment check vacuous.

## 2. The client, under D1=(b)

`_trusted_issuer_available()` (`approval.py:32`) and
`approval_broker_available()` (`approval.py:50`) both `return False`
unconditionally. That is **correct and intended** (RY-04), and **D1=(b) keeps it
that way**: no edit to `approval.py`, no edit to `selfimprove/protected_hashes.json`.

No code in the repository ever connects to the broker's command socket. The
daemon serves `health`/`request`/`execute` on `--command-socket`, but the only
thing that ever opens that socket is the daemon's own tests. So today there is
nothing to probe and nothing that could be probed *safely* — see §1A on why a
bare liveness probe against a UID-only endpoint is not worth wiring.

What D1=(b) buys is the piece that is safe to build now and independently
testable: **`approval_broker_client.py`**, a new module, default-off, wired to
nothing, that encodes the verification rules from §1A:

```
connect(timeout) -> socket | None
  · AF_UNIX SOCK_STREAM | SOCK_CLOEXEC
  · lstat (never stat) the socket path:
        reject symlinks
        require directory owner == broker uid, dir mode 0750
        reject group- or world-writable parent
  · SO_PEERCRED on the connected socket must report the *broker* uid
        (a specific configured uid -- NOT `os.getuid()`; see §1A)
  · bounded read deadline; strict framed decode via approval_transport

authenticate_broker(sock) -> bool        # challenge–response, not a bearer token
  · client sends a fresh 32-byte nonce
  · broker returns HMAC(key, nonce) where the key is broker-only
  · verify with the public half / a client-readable key file
  · a decoy broker on the same path cannot produce the MAC

available() -> bool
  · liveness probe only: connect + authenticate_broker + {"op":"health"}
  · accept only ok:true and an integer `actions`
  · NO caching (D3). Every call re-probes.
  · any failure ⇒ False

# NOT implemented under D1=(b):
#   - no caller of available()
#   - approval_broker_available() is not modified and keeps returning False
```

Three points that follow directly from the owner's correction:

- **The UID required is the broker's uid, not our own.** The earlier draft
  compared against `os.getuid()`, which under today's single-UID deployment
  compares an identity to itself and proves nothing.
- **`health` is liveness only and never enables approval (D4).** This module
  cannot authorize anything; there is no code path here that returns a grant.
  A `True` from `available()` must never be read as permission, and there is no
  consumer that does.
- **No caching (D3).** A cached `True` is how a broker-down window becomes an
  allow. Every call re-probes, and every failure is `False`.

**`health` on the broker side remains unauthenticated**, and the command channel
still dispatches `request`/`execute` on a UID check alone (§1A). Building this
client does not fix that, and this client cannot make it worse because nothing
consumes its result. The command-channel gap is **D6**-blocked, not
client-blocked.

---

## 3. Design assumption that does not hold (affects the broker's premise)

I checked the predecessor document's assumptions against the pinned vendor
behaviour. One is wrong, and it invalidates part of RY-01/NEW-01's premise in the
other direction than assumed:

**There is no `POST /sleep` and no `POST /wake`.** llama-server manages sleep
*automatically* via `--sleep-idle-seconds`; `GET /props` reports
`"is_sleeping": true`, and the **next request transparently reloads the model**
(source: llama.cpp server docs, current as of 2026-12; verified by fetch — see
NOT VERIFIED below for what I could not run).

Consequences:

1. `llama_server.py:121 sleep()` POSTs to a non-existent endpoint and, on the
   `URLError` path, sets `self._sleeping = True` and **returns `True`**. It
   reports success for an operation that never happened.
2. `llama_server.py:137 wake()` POSTs to a non-existent endpoint; the fallback
   (`load()` when `_proc is None`) decides the outcome, so it is *accidentally*
   more honest than `sleep()`.
3. Reported memory reclaim from "sleep" is therefore not attributable to the
   call. Whether the daemon *does* free the model under `--sleep-idle-seconds`
   is a host-observable fact I cannot check here.

This is A1's file. I do not edit it. Exact change is in §5, request R-A1-1.

---

## 4. Security-core audit (my owned files) — reproduced findings

Each was reproduced with a command, not read off the screen.

### A3-01 (P1, reproduced) — `run_capture()` leaks ambient secrets to children

`tools/__init__.py:294` calls `subprocess.run(cmd, capture_output=True,
text=True, timeout=timeout)` with **no `env=`**, so the child inherits the
parent's entire environment.

Reproduction (5 canary secrets set in the parent):

```
LEAKED VARS INTO CHILD: 5
    GITHUB_TOKEN = <value present>
    AWS_SECRET_ACCESS_KEY = <value present>
    OPENAI_API_KEY = <value present>
    ANTHROPIC_API_KEY = <value present>
    CELINA_APPROVAL_ISSUER_KEY = <value present>
```

`CELINA_APPROVAL_ISSUER_KEY` is the approval HMAC key. Handing it to every
`ps`/`free`/`zramctl` child is the most serious item in this audit.

Reachability: `get_system_stats()` (`tools/__init__.py:341-344`) calls
`run_capture` with `uptime`, `free`, `zramctl`, `ps`; also process listing,
`wl-paste`, and other read paths.

Not affected: `run_shell_command`'s bwrap path passes `--clearenv`
(`tools/__init__.py:2468+`), so the *sandboxed* shell path is already clean. The
leak is confined to direct children.

Fix (A3-owned, see D1 for approval): pass
`env=landlock_policy.scrubbed_child_env()` at each call site, and hit
`available_workers()`-style short TTL caching only if measurement shows it
matters. Must be a **shared helper**, not a second copy of the allowlist — the
same mistake #34 exists to prevent.

### A3-02 (P2, reproduced) — multilingual prompt injection bypasses the sanitizer

`_sanitize_tool_prompt_content()` (`router.py:450`) delegates pattern matching
to `_PROMPT_INJECTION_RE` (`router.py:379`), which is **English-only**. The
system prompt in `prompts.py:162` (`_UNTRUSTED_CLAUSE`) is likewise
English-only as an instruction.

Measured (6 payloads, deliberately including the local languages):

```
CAUGHT    EN baseline (known-caught)
BYPASSED  TE: ignore instructions
BYPASSED  TE: you are now / act as
BYPASSED  HI: ignore instructions
BYPASSED  HI: you are now / act as
BYPASSED  TE: override approval
CAUGHT    EN+zero-width obfuscation
```

5 of 6 bypass. `router.py` is **not my file**. Request R-A4-1 in §5.

Honest scope note: this sanitizer is a **defence-in-depth pattern filter, not a
security boundary**, and no regex list will be complete in any language. The
real mitigation is the structural one this whole document argues for — untrusted
text must never be able to *authorize* anything, which the broker already
enforces by construction (the model cannot mint a grant). Do not let a
multilingual regex create a false sense of closure.

### A3-03 (P2, reproduced) — `run_capture()` returns only one of stdout/stderr

`tools/__init__.py:295`:

```python
return (res.stdout or getattr(res, "error", None) or res.stderr).strip()
```

`or` short-circuits on a non-empty stdout, so diagnostics on stderr are silently
dropped whenever the command also prints to stdout. Not a security flaw;
included because it is in the same function I will touch under A3-01 and would
otherwise be a silent behaviour change.

### A3-04 (P3, confirmed by reading) — `CELINA-BROKER-CLIENT` absent

Covered in §2. No code connects to the command socket; the availability
functions cannot probe anything today.

### A3-05 (P2, reproduced) — `visual_intelligence.py:53` runs a subprocess with no timeout

```
$ tools/visual_intelligence.py:52
  subprocess.run(
      ["gnome-screenshot", "--file", str(dst)],
      check=False,
      capture_output=True,
  )
```

No `timeout=`. On a desktop where `gnome-screenshot` never returns — a busy
compositor, or a blocking permission prompt — the calling task is wedged with no
recovery path, and the subsequent `raise RuntimeError("Screenshot capture
failed")` is never even reached.

**This is the only missing-timeout finding I am reporting as a defect.** An AST
scan over the eight `subprocess.*` calls in my owned files flagged two; the
second is excluded below because it is a different question.

### Not a missing-timeout defect: `tools/__init__.py:318` (`Popen`)

An AST scan is mechanical and flagged `launch_detached`'s `subprocess.Popen`
alongside the `gnome-screenshot` call. **I am not reporting it as a missing
timeout**, because a bare `Popen` is not awaited — there is no bound to exceed,
and `subprocess.run(..., timeout=)` has no `Popen` equivalent that would make
this call safer. Adding one would be cargo-culting a fix.

The open question there is genuinely different and belongs to process lifetime,
not to this audit: the detached child is started with `start_new_session=True`
and `stdout/stderr` to `DEVNULL`, so nothing ever reaps it, and nothing bounds
how long it lives. That is a process-lifetime/orphan-reaping question, recorded
as an open question and **not** claimed as a finding with a reproduction. It is
also currently unreachable in practice — `launch_detached` returns `False` before
reaching the `Popen` unless a broker-owned executor is available, and
`_broker_owned_system_executor_available()` returns `False`.

My first pass recorded "no finding at all" here from a hand grep; the AST scan
then over-corrected by treating both calls as one class of defect. The right
answer was in between, and this is it recorded plainly.

### Audited, **no finding** (explicitly stated so silence is not mistaken for a pass)

| Area | Result | Evidence |
| --- | --- | --- |
| SSRF / DNS rebinding | **no finding** | `connectors/base.py:502` delegates to `net_policy.safe_request`; `net_policy` has `validate_public_url`, `is_forbidden_public_ip`, explicit DNS resolver, redirect revalidation, size+timeout caps |
| Sandbox fail-open | **no finding** | `run_shell_command` requires `verify_and_consume` on **both** the bwrap path and the unsandboxed fallback (`tools/__init__.py:2622,2662`); bwrap path uses `--clearenv`, `--unshare-net`, `--die-with-parent` |
| Symlink / TOCTOU (approval path) | **no finding** | `approval_audit.py:55,100` rejects symlinks and opens `O_NOFOLLOW`; socket bind refuses unsafe ownership (see daemon tests) |
| Secrets in logs | **no finding in my files** | grep for `token\|secret\|key\|password` inside log calls in `approval*.py broker*.py policy.py cli_bridge.py prompts.py connectors/*.py` → 0 hits |
| D-Bus / polkit scope | **no finding** | `polkit/org.macubuntu.center.policy` declares one action, `auth_admin`/`auth_admin_keep`, scoped to one helper path with `annotate exec.path` |
| Typed CLI dispatch | **no finding** | `cli_bridge._trusted_cli_dispatch_available()` returns `False`; forbidden flags denied; args must be `list[str]` |

---

## 5. Requests to other agents (R1 — I do not edit these files)

### RY-04 disposition — CONFIRMED, and **intentionally** left as-is

`_trusted_issuer_available()` (`approval.py:32`) and
`approval_broker_available()` (`approval.py:50`) both return `False`. I
reproduced this and then re-read the reasons: the docstrings say they stay
`False` until a verified broker passes independent verification. That is
rule R3 of my brief, stated in code.

**Status: ALREADY CORRECT / DO NOT "FIX".** The finding is not a defect to be
closed by returning `True`; it is the fail-closed default. It only changes when
D1 is approved *and* the §6 handshake exists. Recording this explicitly so a
future pass does not "resolve" it by flipping the constant.

### R-A5-1 · A5 · four stale `XPASS(strict)` markers keep `main` red

**File/lines:** `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`
— `@pytest.mark.xfail(strict=True, ...)` at `:655`, `:701` (reason text cites
"open #106 (PR #111 not yet merged to main)") and `:745`, `:769` (reason text
cites "open #107 (PR #115 not yet merged to main)").
**Exact change:** delete those four `xfail` decorators. The underlying fixes are
merged, so the tests pass; with `strict=True` a pass is reported as a failure.
**Reason:** these four account for **4 of the 8** failures on `main` @
`f8c724b`, and they are why `macubuntu test suite` is red in CI. I did not edit
them because the file is outside my ownership and R4 forbids touching another
agent's markers.

### R-A1-1 · A1 · `llama_server.py:121-135` — `sleep()` must not report success it did not achieve

**File/line:** `macubuntu/features/celina/celina_pkg/llama_server.py:121-135`
`LlamaServer.sleep()`.
**Exact change:** delete the `POST /sleep` attempt; the endpoint does not exist
upstream. Implement either (a) return `self.health()` and let the caller treat
"sleep" as "idle, will reload on next request", or (b) verify via
`GET /props` → `is_sleeping`, mirroring
`llm/lifecycle_router.py:156 unload_model()` which already does exactly this
(`POST /models/unload`, then poll `GET /models`, falling back to `is_sleeping`).
Never `return True` from an `except` branch.
**Reason:** as written, `True` with nothing listening and `True` on HTTP 404;
RY-01 and NEW-01 are the same defect. A caller that believes memory was freed
will over-admit the next model.

### R-A1-2 · A1 · `llama_server.py:84-91` — `Popen` result is not awaited

**File/line:** `llama_server.py:88-93` `load()`.
**Exact change:** after `Popen`, poll `GET /health` (already implemented at
`llama_server.py:113`) up to a bounded timeout before returning; surface
`stderr` on failure instead of `DEVNULL`.
**Reason:** RY-02 — `load()` returns before the server is listening, so an
immediate `chat()` gets `ECONNREFUSED` and the error is attributed to the wrong
layer. Note `wake()`'s docstring already documents this class of bug.

### R-A1-3 · A1 · port collision

**File/line:** `llama_server.py` default port vs Main Brain listener.
**Exact change:** allocate distinct ports (or `:0` + read back), and assert at
startup that the Main Brain and specialist ports differ.
**Reason:** NEW-03 — two `llama-server` instances defaulting to 8080; the
second cannot bind and a request may reach the wrong model. **NOT VERIFIED at
runtime** here (no binary in sandbox); reported as code reading, which is what
the audit row says too.

### R-A4-1 · A4 · multilingual injection patterns

**File/line:** `macubuntu/features/celina/celina_pkg/router.py:379-405`
`_PROMPT_INJECTION_RE`.
**Exact change:** add alternations for the Telugu and Hindi imperatives in
§4/A3-02 (`పట్టించుకోకండి`, `అనదేఖా`-family, `अनदेखा`, `निर्देशों`, `మీరు ఇప్పుడు`,
`अब आप`, `అపరిమిత`, `अप्रतिबंधित`) plus a corresponding clause in
`prompts.py:162`. Add tests with the exact payloads in §4 so the list cannot
regress silently.
**Reason:** 5 of 6 non-English payloads pass through unchanged. Keep the
existing framing that this is a heuristic layer.

---

## 6. Phase 2 mechanics (gated on D6; not implemented under D1=(b))

Default-off setting: `CELINA_APPROVAL_BROKER_ENABLED` (absent ⇒ off). Per D1=(b),
**`approval.py` is not modified at all** — `approval_broker_available()` stays as
it is. This section describes what a future, D6-gated Phase 2 would require; it
is not the current plan and nothing here is implemented.

With it on, `approval_broker_available()` returns `True` **only** when all hold:

1. the client connects and completes the `health` exchange;
2. `SO_PEERCRED` on the server side reports our own uid;
3. the reply is a well-formed frame with `ok: true`;
4. the socket path passed the ownership/mode/symlink checks in §2;
5. the handshake is within its TTL (see D3) — no stale cached `True`.

Any failure ⇒ `False`. A broker crash mid-session must revoke: the client
re-probes on each `verify_and_consume`, and the daemon already revokes grants
when the UI connection dies (`approval_broker_daemon.py:252`, `revoke_session`).

Test matrix required before Phase 2 can merge (each one fails first):

| Case | Expected |
| --- | --- |
| forged grant (constructed object, valid-looking fields) | deny |
| replayed grant (same handle twice) | second denies |
| expired grant (past TTL) | deny |
| altered argument (mutate payload after approval) | deny |
| wrong user (peer uid mismatch) | deny at connect |
| same-process forgery (mint token in-process) | deny |
| broker crash mid-grant | deny, no partial execution |
| UI timeout | deny |
| symlink/TOCTOU between approval and execution | deny |
| broker down | `approval_broker_available()` False |

---

## 7. Owner decisions — ANSWERED, and D6 is new

| ID | Decision | Status |
| --- | --- | --- |
| **D1** | **(b)** — do not edit `approval.py` or any hash manifest. Build the client behind a default-off setting; `approval_broker_available()` stays `False`. | **ANSWERED** |
| **D2** | **Yes** — fix A3-01 and A3-03 in a **separate PR from `main`**: minimal allowlisted env for children, tests that fail before and pass after, every caller re-checked. Screenshot timeout fixed there too. | **ANSWERED** |
| **D3** | **No caching** of the handshake. | **ANSWERED** |
| **D4** | `health` is **liveness only** and **never** enables approval. | **ANSWERED** |
| **D5** | **Yes** — write the host verification checklist. | **ANSWERED** |
| **D6** | **NEW — deployment identity.** Does the owner authorize a dedicated `celina-approval` system user (and, ideally, a separately confined UI process)? Without it, §1A's isolation claims cannot be made and same-UID forgery stays open. | **OPEN** |

D1=(b) makes the dependency explicit: the client is built with the
broker-authentication checks from §1A, wired nowhere, default-off, and
`approval_broker_available()` is **not** modified. Nothing in D1 requires a
protected file.

D2 is a separate delivery on a branch from `main`, so this design branch stays
design-only.

## 8. Baseline health at `f8c724b` (measured, so "gates pass" is falsifiable)

The baseline is **not green**, and none of it is mine. Recorded here so it
cannot be confused with a regression introduced by this work.

```
pytest -q -W ignore tests/      → 8 failed, 5311 passed, 11 skipped, 1 xfailed
ruff check --select F,E9,B      → exit 0, All checks passed!
ruff format --check             → exit 0, 283 files already formatted
bandit -r celina_pkg/ -ll -q    → exit 1, 1 issue: telemetry.py:565 B608 (medium)
verify_layer.sh                 → exit 0, all gates passed (2 host gates skipped)
```

The 8 failures, with cause:

| Test | Cause | Mine? |
| --- | --- | --- |
| `test_agent5_adversarial_verification.py::test_pass5_106_voice_backends_strip_ambient_secrets_from_subprocess` | `XPASS(strict)` — reason says "PR #111 not yet merged", but #111 **is** merged | no |
| `...::test_pass5_106_gear05_retry_reasoning_forwards_keep_alive_zero` | same stale marker | no |
| `...::test_pass5_107_prompts_assemble_neutralizes_prompt_injection_...` | `XPASS(strict)` — "PR #115 not yet merged"; #115 is merged | no |
| `...::test_pass5_107_dispatch_calls_server_unload_before_main_brain_wake` | same stale marker | no |
| `test_phase3b_remediation.py::test_lifecycle_router_*` (×3) | pre-existing, fails identically on a pristine checkout | no |
| `test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` | `telemetry.py:565` B608 | no |

**The project's own R4 forbids editing other agents' xfail markers**, and
`test_agent5_adversarial_verification.py` is not my file. A `strict=True` xfail
turns a *passing* test into a failure once the fix lands, so main is now red
purely because #111 and #115 were merged without retiring their markers. Fixing
it is a four-marker change in one file; I have written it up as R-A5-1 (§5)
rather than doing it. **This is the single highest-value unblock for main's
green CI and it is a five-minute change.**

CI on `main` @ `f8c724b` agrees: `lint` fails at *"Bandit security scan"*,
`macubuntu test suite` fails, `lint-and-security-tests` fails. On my own files:

```
bandit -r approval*.py broker_host.py policy.py cli_bridge.py prompts.py \
        tools/ connectors/ -ll -q   → exit 0, 0 issues
```

## 8A. Test coverage honesty — how much of the suite actually tests the boundary

**Recounted with pytest collection.** An earlier figure I reported (29 marks /
521 tests) was **wrong**; this replaces it.

```
$ cd macubuntu && pytest tests/ -q --collect-only                    → 5331 tests collected
$ pytest tests/ -q --collect-only -m fail_closed_boundary
                                                    → 114/5331 collected (5217 deselected)
$ pytest tests/ -q --collect-only -m "not fail_closed_boundary"
                                                    → 5217/5331 collected (114 deselected)
```

**5217 of 5331 tests (97.9%) run with the fail-closed approval seam stubbed
open. 114 tests keep the real seam.** The two selections sum to 5331, which
confirms the split.

`tests/conftest.py:62-84` is an `autouse=True` fixture that returns early only
for `@pytest.mark.fail_closed_boundary`. For every other test it patches
`approval._trusted_issuer_available` → `True`,
`mcp_loader._trusted_mcp_broker_available` → `True`, and all **twelve** entries
in `_BROKER_EXECUTOR_SEAMS` → `True`.

Consequence: in 97.9% of the suite the production fail-closed behaviour is
replaced by a constant, so "passing" says nothing about real authorization. The
114 marked tests are the ones that carry weight for the security boundary. I ran
that subset explicitly and it is green.

## 9. NOT VERIFIED (needs a real host / binary)

- llama-server sleep behaviour on the pinned binary — **no binary in this
  sandbox** (`which llama-server` → not found; `models/` contains only
  `README.md`). The "no `/sleep` endpoint" claim is from current upstream docs,
  not from an executed request against the pinned build.
- Live `SO_PEERCRED` enforcement with a genuine second UID — the daemon tests
  inject credentials; they do not create a second user.
- Real systemd user-unit hardening (`PrivateNetwork`, `RestrictAddressFamilies`,
  `ProtectProc`) — no user systemd manager here.
- End-to-end human approval through the GTK view — no display.
- Any claim about memory actually being reclaimed after idle sleep.

## 10. Found, not fixed (outside my ownership, recorded not actioned)

- `telemetry.py:565` — bandit B608 medium (f-string SQL). Pre-existing; makes
  `test_bandit_ll_is_clean` red at baseline. Not mine; recorded so the baseline
  failure list is explained.
- `tools/__init__.py:295` also drops stderr when stdout is non-empty (A3-03) —
  mine, tracked above, deliberately not fixed in this design-only commit.
