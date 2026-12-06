# Where `start_conversation()` should be called — and who owns it

**Not wired. This is a location report, per instruction.**

`start_conversation()` exists in PR B but **nothing calls it**. Until something
does, every session still shares `'default'` and the function is inert. This
document says exactly where the call belongs, what is broken at that spot today,
and who has to decide the parts a code change cannot decide.

---

## 1. The current call site — and the bug in it

`island_ui.py:1429` already implements a "new chat" affordance:

```python
def _clear_chat(self, _btn) -> None:
    if self._router is not None:
        self._router.db.clear_history()
    self.response_label.set_text("Short-term conversation history cleared.")
```

It is bound to a UI button and is the natural place. It is also **wrong in two
ways**, both of which `start_conversation()` fixes:

1. **`clear_history()` is global, not per-conversation.**
   ```python
   def clear_history(self) -> None:
       with self._lock, self._conn:
           self._conn.execute("DELETE FROM conversations")   # no WHERE
   ```
   It deletes *every* conversation in the database. Once conversations are
   properly scoped, "new chat" in one window would destroy another window's
   history. Replacing the delete avoids that entirely.

2. **It deletes instead of switching.** After `clear_history()` the router keeps
   writing to `'default'`. So "clear" is a destructive reset, not a new
   conversation — and it loses anything the user may have wanted to return to.

The correct body is a one-line swap:

```python
def _clear_chat(self, _btn) -> None:
    if self._router is not None:
        self._router.start_conversation()      # switch; does not destroy
    self.response_label.set_text("Started a new conversation.")
```

`clear_history()` should not be deleted — it is still the right call for an
explicit "forget everything" action, which is a different button and a
different, confirmable user intent.

---

## 2. Every place that would need to follow

`CelinaRouter` is constructed in six places. A conversation id is per-router
*instance* state, so each constructor is a decision point:

| Site | Context | Needs `start_conversation()`? |
|---|---|---|
| `island_ui.py:1046` | the desktop island UI | **yes** — the primary surface, at `_clear_chat` |
| `router.py:4340` | `ask()` one-shot module function (`return CelinaRouter().ask(...)`) | **yes** — a one-shot call is its own conversation |
| `router.py:4524` | CLI entry (`main`) | **yes** — a CLI session is a conversation |
| `dbus_service.py:288` | the D-Bus daemon | **yes**, per client connection, not per process |
| `selfimprove/wiring/_eval_worker.py:112` | eval worker | **no** — `route_for_autonomy` runs, not a chat |
| `tools/bench_latency.py:246`, `tools/bench_startup.py:144` | benchmarks | **no** — synthetic load |
| `autonomy/engine.py:988` | autonomy jobs | **no** — jobs are correlated by job id, not a chat session |
| `island_ui.py:1046` / hotspot | long-lived UI router | must **resume** an id, not mint one, across restarts |

### The restart question — this is the part that needs a decision

If the UI mints a new id on every launch, a user who closes the island and
reopens it loses the conversation they were having. If it persists the id, it
needs somewhere to persist it and a rule for when it rotates.

`start_conversation()` deliberately does **not** persist anything. Persistence
is policy, and policy belongs with the owner, not in a helper.

---

## 3. What has to be decided, and by whom

| Decision | Why it is not a code change | Owner |
|---|---|---|
| **Does "new chat" regenerate on every UI launch, or resume the last one?** | Directly changes whether history survives a restart. Both are defensible; they are different products. | Product / UX owner |
| **Is a conversation per window, per device, or per user account?** | Determines whether `dbus_service.py` mints per connection or per process. | Product owner + whoever owns the daemon's connection model |
| **Should the id persist, and where?** (`XDG_STATE_HOME` file, the `conversations` table, a `sessions` table) | Needs a durable schema decision and a rotation rule. | Owner, with the Agent 3 (security core) review if it lands in SQLite |
| **What happens to `/why` after a switch?** | `last_trace` is a single unlocked attribute overwritten per turn (`router.py:610`, written at 1059/1171/1212/2613/2648…). After a switch it still shows the *previous* conversation's trace. Fixable by keying the trace on the request id — a natural follow-on to RY-06. | Engineering; flag to owner |
| **`clear_history()` semantics** | Global delete becomes surprising once conversations are real. Does it stay global? Become per-conversation? Require confirmation? | Product owner |

---

## 4. What I would do, if told to proceed

Minimal, in order:

1. `_clear_chat` → `start_conversation()`; keep `clear_history()` for a separate
   confirmed "forget everything". **One-line change, no schema impact.**
2. `router.py:4524` (CLI) and `router.py:4340` (one-shot) → mint at entry. Each
   invocation is self-contained by definition.
3. `dbus_service.py:288` → mint per client connection, which requires deciding
   whether connections map to conversations (§3, row 2).
4. Persistence and resume — **only after** §3 rows 1–3 are answered.

Steps 1 and 2 are safe and reversible. Step 3 is not, without the product
answer.

---

## 5. What this PR does *not* do

- It does not call `start_conversation()` anywhere.
- It does not change `_clear_chat`.
- It does not add persistence.

The function is present and tested; the wiring is left to the owner's decision.
