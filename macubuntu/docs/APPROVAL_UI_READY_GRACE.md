# The 0.25 s UI-ready grace: why it is not an exploitable delay or race

Applies to `approval_broker_daemon._handle_request`, constant
`_UI_READY_GRACE_S = 0.25` (`approval_broker_daemon.py:114`, wait at `:570`).
Added in PR #138 so a request that legitimately arrives a few milliseconds
before the trusted UI finishes its handshake is not denied over scheduling
jitter.

---

## 1. Where the wait sits

```
create_request(...)                      <- pending entry stamped, TTL starts
if self._ui_conn is None:                <- ONLY when no UI is published
    self._ui_ready.wait(min(0.25, decision_timeout / 4))
ui = self._ui_conn
if ui is None: deny "approval_ui_unavailable"
```

Three things about that placement do the work:

1. It is taken **only when no UI is published**. In normal operation a UI is
   connected and the branch is never entered — the grace costs exactly zero.
2. It is taken **outside every lock**. `_ui_lock` is released before it, and the
   broker lock is not held (the pending entry was committed by
   `create_request`). It cannot block another thread's locking, another
   request's decision, or the UI accept loop.
3. It is taken **per command connection thread**, of which there is one per
   connection. The wait is on a `threading.Event`, not a shared queue, so
   concurrent requests do not queue behind one another.

## 2. What it can and cannot change

The wait sits between "request created" and "hand the card to the UI". Two
outcomes are possible after it:

| Situation | Without the wait | With the wait |
| --- | --- | --- |
| No UI ever connects | deny immediately | deny after ≤0.25 s |
| UI connects within the grace | deny (race lost) | card delivered, human decides |
| UI already published | card delivered | card delivered, no delay |

**It cannot turn a denial into an approval.** The only new outcome it enables is
"a human is shown the card". Every other path still ends in
`approval_ui_unavailable`, and the request is burned with
`accept_ui_response(..., False)` on the way out.

**It cannot extend a grant's life.** A grant is minted by the UI's decision, and
its deadline is stamped at `create_request` — the wait consumes grace from the
front of the TTL, it does not extend it. This is why the constant is capped at
`decision_timeout / 4` as well as 0.25 s: at a 1 s decision timeout the grace is
0.25 s (25% of the TTL). An earlier revision used a flat 1.0 s and consumed 100%
of a 1 s TTL, which made `test_expiry_fails_closed` fail intermittently — the
approval expired while the daemon waited for the UI to be ready to show it.

## 3. Why it cannot be chained into a delay

The obvious attack is: hold the UI away, send many requests, and have each one
burn 0.25 s serially, starving the daemon. Measured against the real daemon:

```
no UI at all, one request        -> {'error': 'approval_ui_unavailable'} in 0.253 s
40 concurrent no-UI requests     -> wall clock 0.303 s, all 'approval_ui_unavailable'
pending entries left afterwards  -> 0
```

40 requests cost 0.303 s of wall clock, not 40 × 0.25 s. The waits are parallel
because they run in independent connection threads on independent Events. The
cost per connection is bounded at one grace, and the aggregate cost does not
grow with the number of connections.

These two figures were measured **before** the Event-lifecycle fix in §6, on a
build where the wait always served its full grace - i.e. the worst case. The fix
can only shorten a wait (a UI that becomes ready wakes it early), never lengthen
one, so these remain valid upper bounds.

The wait is also not free-running: `Event.wait(timeout)` returns immediately when
the event is already set, and the branch is skipped entirely once a UI is
published, so an attacker cannot repeatedly re-arm it on the same connection —
each `request` needs a fresh `create_request`, whose pending entry is burned on
the denial path.

## 4. Why it cannot be raced into an approval

- The card is sent to the UI **after** the wait, while holding `_ui_lock`, so a
  UI that disconnects during the grace is caught by the `_ui_conn is None` check
  inside the lock; the request is burned and denied.
- A decision can only arrive for a request that is in `_waiters`, and the
  waiter is registered together with the card send. There is no window in which
  a card is outstanding but has no waiter.
- The grant is bound to a composite session covering **both** the requester's
  connection and the UI connection, so a grant minted after the grace still
  dies if either peer goes away.
- The pending entry is keyed by a 32-byte `secrets.token_hex` request id, so two
  concurrent requests cannot collide on a waiter.

## 5. What a hostile same-UID process can still do — honestly

The grace is not the weakest link, and nothing here should be read as claiming
the daemon is hardened against its own UID:

- **A same-UID process can open command connections at will.** Each costs a
  thread and a pending slot. The broker's 128-entry pending+grants cap
  (`create_request`: "approval queue full") means 128 concurrent requests can
  make a legitimate request fail. That cap is pre-existing on `main` and is not
  introduced by the grace; the grace neither widens nor narrows it.
- **A same-UID process can connect to the UI socket**, though it must present the
  launcher-issued 32+ byte secret to get past `ui_hello`.
- `SO_PEERCRED` proves UID only. None of this is isolation.

## 6. The Event lifecycle (fixed in the same commit as this note)

An earlier revision of this document recorded a defect: `_ui_ready` was
constructed and awaited but never set, so the early exit never engaged and every
no-UI request served its full grace. The measurements in §3 were taken on that
build, which is why they show ~0.25 s even for a healthy case.

Now:

| Moment | Action | Effect |
| --- | --- | --- |
| handshake completes, UI published (under `_ui_lock`) | `_ui_ready.set()` | a thread parked in the grace wakes immediately |
| `_teardown_ui` clears the published connection (under `_ui_lock`) | `_ui_ready.clear()` | a later request waits out its own grace instead of trusting a stale flag |
| never published | untouched (`False`) | the grace is always served, then denial |

Measured after the fix:

```
at rest          : False
after handshake  : set=True   the parked wait returned in 0.001 s
after teardown   : set=False  (ui_conn=None)
```

Both mutations happen inside the same `_ui_lock` region that publishes and
unpublishes the socket, so the flag and the socket it stands for cannot
disagree: there is no window in which `_ui_ready` is set while `_ui_conn` is
`None`, or the reverse.

Pinned by `test_fix_ui_ready_is_set_on_publish_and_cleared_on_teardown`,
`test_fix_wait_returns_early_when_a_ui_connects_within_the_grace`,
`test_fix_wait_still_denies_when_no_ui_ever_connects` and
`test_guard_ui_that_connects_and_disconnects_within_the_grace`.

## 6a. Threat model: a foreign peer can burn the owner's grant

The owner asked for this residual risk to be stated.

**The behaviour.** A grant is spendable only by the session it was minted for.
If any other peer presents it, `execute_checked` denies — and, because the
pre-existing invariant is that *any* denial burns the grant, the entry is
consumed. The rightful owner's subsequent attempt is then denied too, and the
human must approve a fresh request.

Confirmed both at broker level and through the daemon. Cost is bounded to
**exactly one approval**: a freshly requested grant behaves normally
(`test_fix_a_foreign_attempt_burns_the_owners_grant`).

**Who can do it.** On the command channel, any process that can open a
connection to `--command-socket` **and** knows a live grant handle. The socket
is mode 0600 and the peer must match `--expected-uid`, so the attacker is a
same-UID process. This is not an exotic position: the assistant, any MCP server,
any process the user launches.

**Why it cannot be leveraged into something worse.** The attacker gains nothing:

- it cannot obtain a dispatch — its own attempt is denied;
- the owner's grant is dead, so the attacker cannot "rescue" it later either;
- a fresh approval is required, and a fresh approval needs the human to interact
  with the trusted UI;
- there is no path from burning a grant to minting one.

**What it can still do.** A repeated denial of service: burn each approval as it
is minted, so a sensitive action can never complete. That is a liveness attack
on approvals, not a confidentiality or integrity break. Observationally the
owner sees a denial with reason `principal_bytes_or_session_mismatch` in the
audit log, which is the intended detection signal — but only if someone reads
the audit log.

**Why burning is the right choice anyway.** The alternative — deny the foreign
attempt and leave the grant live — makes every handle a guessing oracle that can
be retried indefinitely, and turns a failed attempt into a free probe. Burning
gives an attacker one attempt per human approval. That is the cheaper failure.

**Not addressed here, and deliberately out of scope:**

- a same-UID process can also exhaust the 128-entry pending+grant cap in
  `create_request` (`approval queue full`), which is a separate pre-existing
  denial path;
- nothing in this design stops a same-UID process from connecting as the UI if
  it knows the launcher-issued secret;
- `SO_PEERCRED` proves UID, not intent, and none of the above is isolation.

**Residual risk, stated plainly:** an attacker already running as the session
user can prevent any brokered action from completing by burning its approval.
They cannot make one happen. If availability of brokered actions under a
compromised same-UID process matters, the mitigation is detection (alert on
`principal_bytes_or_session_mismatch`) plus reducing the number of approvable
actions, not a change to the burn rule.

## 7. Not verified

- Behaviour with a real GNOME/GTK UI process and a real systemd user manager: the
  sandbox has neither. All measurements use plain AF_UNIX sockets in-process.
- Wall-clock numbers are from this machine and are indicative, not a benchmark.
- I did not test a UI that connects, authenticates, and disconnects entirely
  within the grace window.
