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

## 6. A defect found while writing this note (NOT fixed here)

`self._ui_ready` is **never set**. `_ui_ready.set()` after a successful
handshake and `_ui_ready.clear()` on teardown were lost from the commit; only the
`threading.Event()` construction (`:276`) and the `.wait()` (`:570`) are present.

Observed:

```
_ui_ready.is_set() at rest                    : False
_ui_ready.is_set() after a good handshake     : False   (ui published: True)
wait when the UI is absent                    : 0.250 s
```

Consequence: the early-exit never engages, so the wait **always** runs its full
grace instead of returning as soon as a UI becomes ready. It does **not** create
an exploit — it is still bounded at 0.25 s, still parallel, still outside every
lock, and still ends in a denial when no UI connects (the measurements in §3 were
taken on exactly this build). It is a latency defect in the opposite direction
from the one that matters: a request that arrives during a handshake waits a
full grace before seeing the UI at all, instead of proceeding immediately.

The tests in `tests/test_gate47_session_binding_and_revoke_all.py` assert the
properties that must hold either way — bounded wait, no pending-entry leak, every
no-UI path denies — and do **not** pin this defect, so fixing it will not break
them. Fixing it is one `set()` and one `clear()`; **not done in this PR** without
the owner's say-so, because #138 is under independent review.

## 7. Not verified

- Behaviour with a real GNOME/GTK UI process and a real systemd user manager: the
  sandbox has neither. All measurements use plain AF_UNIX sockets in-process.
- Wall-clock numbers are from this machine and are indicative, not a benchmark.
- I did not test a UI that connects, authenticates, and disconnects entirely
  within the grace window.
