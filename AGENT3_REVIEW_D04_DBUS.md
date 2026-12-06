# Agent 3 review — D-04 D-Bus caller authentication (requested by owner)

**Status: PARTIAL. The document under review was not supplied, so this review is
split into (A) what I could verify myself, and (B) what I could not review.**

Base: `main` @ `27b9254`. Every claim below is from reading and executing the
code in this repository, not from Agent 4's design text.

---

## A. Verified against the code — these are real, today

### A-1. `Unknown must deny` is VIOLATED. An unverifiable caller is allowed. (critical)

`verify_caller_uid()` handles unknown correctly on its own
(`dbus_service.py:164-172`): `caller_uid is None -> (False, "Denied: unable to
verify caller Unix UID.")`.

**But no caller reaches that path.** Every public method substitutes the
*expected* UID whenever the argument is `None`. There are **14** occurrences of
this exact expression:

```
dbus_service.py:175   ok, err = self.verify_caller_uid(self.expected_uid if caller_uid is None else caller_uid)
dbus_service.py:199, 226, 243, 247, 263, 269, 276, 294, 315, 327, 350, 374   (same)
dbus_service.py:361   uid = self.expected_uid if caller_uid is None else caller_uid
```

The real handler passes `uid` from `_resolve_sender_uid()` (`:409-424`), which
returns `None` when `GetConnectionUnixUser` fails (`:423 except Exception:
return None`). That `None` then becomes the expected UID, the check compares the
expected UID to itself, and the call proceeds.

Executed proof:

```
verify_caller_uid(None)          -> (False, 'Denied: unable to verify caller Unix UID.')
get_status(caller_uid=None) ok   -> True   <-- should be False
get_status(caller_uid=4000) ok   -> False  ('caller UID 4000 does not match ... 1000')
```

So a *known wrong* caller is denied, and an *unknown* caller is allowed. That is
the exact inversion of the stated rule, and it is the single most important item
in this review. `set_focus_mode`, `offload`, `ask_prompt`, `submit_goal`,
`undo_last` are all behind the same expression.

**Required change:** delete the substitution in all 14 places. Pass
`caller_uid` through unchanged so `None` reaches `verify_caller_uid` and returns
`False`. If the default is kept for in-process/testing callers, it must be an
explicit separate entry point, never the default of a D-Bus-reachable method.

### A-2. `GetConnectionUnixUser` failing must deny the whole call, not just yield `None`

`:423` swallows every exception and returns `None`. Combined with A-1 that is
fail-open; even after A-1's fix, the failure should be audited and the reply
should carry a reason, not be indistinguishable from a plain denial. **Required:**
log the D-Bus error and audit the event.

### A-3. A same-UID check is not isolation — confirmed, and it is the only check there is

`_resolve_sender_uid` proves the caller's **UID**, nothing more. Every process
under the same desktop UID — including the assistant, any MCP server, any
browser-spawned process — passes it. Per the owner's standing rule, a same-UID
check must not be described as isolation, and the design must not rest on it.

This matters concretely for the approval path: the broker **is** designed around
SO_PEERCRED same-UID (`approval_broker_daemon.py`, docstring: "SO_PEERCRED
proves UID, not intent"). If the D-Bus design claims an approval from the island
is trustworthy because both ends are the same UID, it inherits that gap verbatim.

### A-4. `ApprovalResolved` has NO sender verification on the consuming side. (high)

The consumer is `tools/visual_intelligence.py:126-141`:

```python
def on_signal(msg):
    if (
        msg.message_type is not None
        and msg.message_type == MessageType.SIGNAL
        and msg.path == "/org/macubuntu/CelinaIsland"
        and msg.interface == "org.macubuntu.CelinaIsland"
        and msg.member == "ApprovalResolved"
    ):
        sig_id, accepted = msg.body
        if sig_id == req_id and not decision.done():
            decision.set_result(bool(accepted))
```

There is **no `msg.sender` check**. `req_id` is `uuid.uuid4().hex[:12]`
(`:129`) — 48 bits, generated client-side, and the whole decision rests on it.

A same-UID process can therefore call `RequestApproval`/emit `ApprovalResolved`
on `/org/macubuntu/CelinaIsland` and satisfy this listener. Note the signal path
is owned by the **shell extension**, so this is not merely "another user on the
bus": on a session bus, any of the user's own processes can impersonate it.

**Required change:** verify `msg.sender` equals the well-known `org.gnome.Shell`
owner (resolve the name to a unique name via `GetNameOwner`, compare, and treat
a resolution failure as deny). Also verify the *signal signature* is `(sb)` and
that the sender is the same connection that was asked.

### A-5. Request-ID reuse by a blind listener

The id is client-chosen and the listener accepts the **first** matching id
(`not decision.done()`). Consequences the design must state:

- A stale or replayed `ApprovalResolved` for a previously used id resolves a new
  request if the id repeats. 48 random bits makes accidental collision
  unlikely, but the *server* does not scope ids to a connection, so the design
  must not rely on the client's randomness for correctness.
- The consumed id is never invalidated at the emitter.

**Required change:** the id must be scoped and single-use at the **emitter**
(the extension must reject an id it has already resolved, and reject an id it
never issued), the listener must accept an id **at most once** and reject
anything after the first resolution, and the id should be at least 128 bits.

### A-6. Card replacement — the current emitter drops the outstanding request silently

`approvalCard.js:39-40`:

```js
RequestApproval(requestId, title, summary, actionLabel) {
    this._dismissCurrent(null, false);
```

A second request **dismisses the first with `null`** and does not emit
`ApprovalResolved` for it. The first caller then blocks until its own 45 s
`asyncio.wait_for` expires and returns `False` (`visual_intelligence.py:148-151`).
Deny-by-default, which is the right direction, but:

- nobody learns *why* — a superseded request is indistinguishable from a
  timeout or a user dismissal;
- there is no audit of the supersede;
- two callers can fight, each cancelling the other's card.

**Required change:** on replacement, emit `ApprovalResolved(old_id, false)` with
a distinct reason, audit `approval_card_replaced`, and bound the number of
in-flight requests (at most one pending per sender, or a hard cap) so a caller
cannot indefinitely deny another's approvals by spamming `RequestApproval`.
That last point is a denial-of-service the current code does not prevent.

### A-7. Approval failure modes conflate deny with breakage

`request_island_approval` returns `False` for: no `dbus-fast`, introspection
failure, call failure, timeout, dismissal. Every path is "not approved", which is
safe, but the caller cannot distinguish "a human said no" from "the approval
mechanism is broken". Marking unknown as deny is correct; *collapsing* it into an
ordinary denial is not. **Required change:** return a discriminated result
(`approved | denied | unavailable | timeout`) and make `unavailable` loud.

### A-8. `ApprovalResolved` is not the broker's approval

Nothing connects the island's `ApprovalResolved` to `ApprovalBroker`. The broker
mints grants from `accept_ui_response(...)` with a session; the island path
produces a bare boolean. So the design must not imply the D-Bus card is an
approval in the broker's sense. If it is meant to become one, that is a separate
integration with the session binding my G2 work adds, and **the boolean is not
enough** — the broker needs the card's request id, payload hash and the deciding
session.

---

## B. What I could NOT review — the document is missing

The owner asked me to review "Agent 4's D-04 D-Bus design (PR #137 branch)" for
caller authentication, broker identity, `ApprovalResolved` sender verification,
card replacement and request-ID reuse.

**`PR #137` does not contain that design.** Its own body says:

> **D-04 (...) and the D-04 DBus caller-check design doc are removed from this
> PR** and spun out to a separate draft PR that is **BLOCKED on the caller
> check**.

That separate draft PR **does not exist** (`gh pr list --state open` shows
#138, #137, #136, #135, #131 — no D-04 PR). The doc was in an earlier revision of
#137 that was force-pushed away:

- the live branch head `96ff9d8` has parent `27b9254` directly and touches only
  `backend.py`, `metadata.json` and two test files;
- `git log --all -- '*DESIGN_D04*'` across every ref: no hits;
- `git fsck --lost-found` in the clone: no dangling objects;
- PR timeline shows a single `head_ref_force_pushed` to `96ff9d8`; the
  superseded commit is not in any ref and GitHub does not expose orphaned
  objects.

So I cannot review the design's own text. **I am not going to guess at what it
says.** Specifically still open, because only the document can answer them:

1. **Broker identity** — does the design pin the bus-name owner of
   `org.gnome.Shell` / the broker name, resolve it to a unique name, and check
   the peer is the *expected* owner rather than merely the current one? GNOME
   Shell can be restarted; a design that caches the owner without handling
   `NameOwnerChanged` will accept the replacement.
2. **Whether the design repeats the same trap at the method-call boundary** — the
   `None-into-expected` substitution in A-1 is in code today; if the design
   overlooks it, the document is wrong regardless of what it says elsewhere.
3. **Where the decision is made** — extension-side (in the shell process, where
   a compromise of the shell is unavoidable) versus broker-side.
4. **Whether the design treats a same-UID check as isolation** — per the owner's
   rule, it must not.
5. **How `ApprovalResolved` sender verification is specified**, including the
   `NameOwnerChanged` race between resolving the name and comparing it.

To proceed I need one of:

- the path of the design document in the repo (or the branch/commit that holds
  it), or
- the spun-out draft PR opened, or
- the document pasted into the conversation.

---

## C. Required changes, summarised

| # | Change | Blocks |
|---|---|---|
| 1 | Remove the 14 `self.expected_uid if caller_uid is None` substitutions; unknown must reach `verify_caller_uid` and deny (A-1) | **yes** |
| 2 | Verify `msg.sender` against the resolved owner of `org.gnome.Shell` before trusting any `ApprovalResolved` (A-4) | **yes** |
| 3 | Emit, audit and reason-code a card replaced by a newer request; cap in-flight requests per sender (A-6) | **yes** |
| 4 | Make request ids ≥128 bits, single-use at the emitter, at-most-once at the listener, and reject unissued ids (A-5) | **yes** |
| 5 | Distinguish `unavailable`/`timeout` from `denied` (A-7) | no, but required before any claim of "approval works" |
| 6 | Audit `GetConnectionUnixUser` failure (A-2) | no |
| 7 | State plainly that a same-UID check is not isolation, and do not rely on it (A-3) | **yes**, as a documentation rule |
| 8 | Do not represent the D-Bus boolean as a broker approval unless it is integrated with a bound session (A-8) | **yes**, as a documentation rule |

Items 1 and 2 are exploitable today and are not design questions. They are worth
fixing in code whether or not the design document ever appears.

---

## D. Not done, deliberately

- **No protected file edited.** `approval.py`, `config.py` and the manifests are
  untouched by this review.
- **No code change made.** This is a review, as asked. Items 1 and 2 are one-line
  and ~15-line changes respectively, in `dbus_service.py` and
  `visual_intelligence.py`, both unprotected — say the word and I will implement
  and test them.
- **Nothing claimed about `ApprovalResolved` message-signature handling** in the
  extension: `approvalCard.js` emits `(sb)` and the consumer unpacks two values,
  which agree; I did not test a malformed signature.
- **Live D-Bus behaviour NOT VERIFIED**: this sandbox has no session bus and no
  GNOME Shell. All of the above is from source reading plus in-process execution
  of `CelinaDBusBackend`, which is enough for A-1 but not for A-4/A-5/A-6.

---

## E. Adjacent, per the owner's message

### E-1. `#131` is superseded by `#135`; unit file will not conflict

Confirmed. #135's only change to
`macubuntu/system/systemd/celina-approval-broker.service` is the
`SystemCallArchitectures=native` block, which is byte-identical to #131's. The
#131 commit is redundant.

I have **not** closed #131 — that is the owner's call, and it is still a draft
awaiting sign-off. Say the word and I will close it.

Basing new branches on main after #135 merges: agreed, and already verified as
unnecessary for the open PR. My `#138` touches the **same unit file** (adds
`--expected-uid` and a comment block). I ran the real merge locally:

```
git checkout agent3/g2-g3-uid
git merge --no-commit --no-ff arena/873f7c55-rayanos   # = #135
  Auto-merging macubuntu/system/systemd/celina-approval-broker.service
  Automatic merge went well; stopped before committing as requested
--- conflicts: (none) ---
```

The resulting file carries all three of `--expected-uid`,
`Environment=PYTHONPATH=` and `SystemCallArchitectures=native`. Different hunks,
so no conflict. #138 was also built on `27b9254` (current main), not on #131's
branch, so it does not inherit #131's commit.

**One caveat I cannot remove by rebasing:** #138 contains a *comment block* in
that same file. If #135 merges first, #138 needs a trivial rebase (not a
conflict resolution) or the merge commit is fine as tested. If a future PR edits
the same comment region, it will conflict — so keep unit-file comments out of
other PRs.

### E-2. D-02 root helper review — waiting on Agent 2

Not started: **no D-02 root helper PR or document exists yet.** Searched open
PRs (#138, #137, #136, #135, #131), branch names, and the repository for `D-02`:
nothing. Per the owner's instruction I will include that review when Agent 2
opens it. I have not substituted a guess for the missing artifact.
