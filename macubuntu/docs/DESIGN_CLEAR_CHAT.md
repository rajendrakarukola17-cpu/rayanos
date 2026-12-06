# Design note: conversation-scoped clear vs "new chat"

**Status: DESIGN ONLY. `island_ui.py::_clear_chat` is unchanged. Awaiting the
owner's decision.**

---

## 1. What `_clear_chat` does today

`island_ui.py:1429`:

```python
def _clear_chat(self, _btn) -> None:
    if self._router is not None:
        self._router.db.clear_history()
    self.response_label.set_text("Short-term conversation history cleared.")
```

`memory.py:720`:

```python
def clear_history(self) -> None:
    with self._lock, self._conn:
        self._conn.execute("DELETE FROM conversations")
```

`DELETE FROM conversations` — **no `WHERE` clause**. The table is the store for
every conversation on the machine.

---

## 2. What that actually does — measured, not inferred

### 2.1 It is global

Three conversations, one clear:

```
before clear -> total rows: 3
  conv-A: 1
  conv-B: 1
after clear_history() -> total rows: 0
  conv-A: 0
  conv-B: 0
```

Conversation B's history is destroyed by a button pressed in conversation A.
Today every session shares `'default'`, so this is masked — there is only ever
one conversation to lose. **The moment PR B's `start_conversation()` is wired
up, this becomes a live data-loss bug.**

### 2.2 It does not actually clear — compacted memory survives

`clear_history()` deletes `conversations` rows only. Episodic compaction moves
old turns into `episodes` (+ `memory_fts`) and those are **not** touched:

```
episodes created by compaction: 1
before clear: {'episodes': 1, 'memory_fts': 1, ...}
after clear : {'episodes': 1, 'memory_fts': 1, ...}
SURVIVE: episodes, memory_fts, ...
```

So a user who presses "clear" and asks "what did we talk about last week" can
be answered from the compacted episode of the conversation they just cleared.
The UI says **"Short-term conversation history cleared"** — the word *short-term*
is doing a great deal of work, and the user has no way to know that summaries
survive.

Related tables that also survive, for the same reason: `knowledge_triples`,
`facts`, `compiled_knowledge`, `memory_vectors`, `kg_triples`, `goals`,
`habit_patterns`, `skills`, `skill_runs`, `sensory_schemas`, `reminders`.

---

## 3. Two different operations, currently conflated

The button means one of two things, and the current code does neither well.

| | **New chat** | **Clear this conversation** |
|---|---|---|
| Intent | start a fresh thread, keep the old one | remove the current thread's memory |
| On `conversations` | insert nothing; switch id | `DELETE ... WHERE conversation_id = ?` |
| On `episodes` | keep | keep? or delete summaries derived from it? |
| On derived knowledge | keep | **the hard question** — see §4 |
| Reversible | yes, the old conversation is still there | no |
| Should confirm | no | **yes** |
| Scope | this UI session | one conversation id |
| Implementation | `router.start_conversation()` | needs a new `MemoryDB` method |

**"New chat" needs no deletion at all.** PR B's `start_conversation()` already
does exactly this: it mints a new id and makes it current, leaving prior rows
intact and reachable by id. It is a one-line change and it is *safer* than what
ships today, because nothing is destroyed.

---

## 4. The migration risk — this is the part that needs a decision

Deleting rows is easy. Deciding **what else must go** is not, because memory is
a derived graph:

```
conversations ──compaction──> episodes ──> memory_fts (searchable)
      │
      └──> knowledge_triples / facts / compiled_knowledge / memory_vectors
```

Every arrow is derived data. Deleting the source and keeping the derivative
means the derivative still answers questions about deleted content — §2.2
demonstrates this for `episodes`.

Deleting the derivatives raises problems with no obvious answer:

1. **They are not keyed by conversation.** `episodes` has `summary`,
   `key_entities`, `cloud_safe`, `created_at` — **no `conversation_id` column**.
   There is currently no way to say "delete the episodes that came from
   conversation A". A schema migration would be required *before* a scoped
   clear could delete summaries at all.
2. **One episode can summarise several conversations.** Compaction batches the
   oldest 40 rows globally (`ORDER BY id ASC LIMIT 40`), not per conversation.
   So an episode may mix A and B. Deleting it to honour A's clear would destroy
   B's memory too — the same bug as §2.1, one layer down.
3. **Derived knowledge has no provenance.** If `conv-A` taught the system "the
   user's rent is 2000", that may now be a `knowledge_triple` with no pointer
   back to the conversation. Deleting the conversation leaves the fact.
4. **Deletion is irreversible and there is no backup.** No soft-delete, no
   tombstone, no export-before-delete.

### Migration options

| Option | Cost | Risk |
|---|---|---|
| **A. Leave global, rename the button** to "Reset all memory" + confirm dialog | lowest | honest, but loses the feature |
| **B. Scope `conversations` only** (`WHERE conversation_id = ?`), leave derivatives | low | "clear" still leaves summaries answering questions — §2.2 |
| **C. Add `conversation_id` to `episodes`, compact per conversation, then scope deletes** | high — schema migration + compaction rewrite + backfill for existing rows | correct, but a real migration on a live table |
| **D. C + provenance on derived knowledge** | highest | the only version where "clear" means what a user expects |

Option **C** is the minimum that makes the word "clear" truthful. Option **D** is
where this eventually has to go. Neither is a one-line change, and both need a
migration plan for existing installs.

---

## 5. What I recommend, pending your decision

**Split the two operations and ship them separately.**

1. **Immediately: "New chat" uses `start_conversation()`.** Non-destructive,
   already implemented and tested in PR B, no schema change. `_clear_chat`'s
   body becomes one line. This is safe to land as soon as conversations are
   real.
2. **Rename the destructive button** to "Reset all memory", require a
   confirmation, and change the confirmation text to say summaries survive —
   until option C lands. Do not leave a button labelled "clear" that does not
   clear.
3. **Option C as its own PR**, with a migration: add `conversation_id` to
   `episodes`, backfill `'default'` for existing rows (they *are* all from the
   default conversation — nothing else has ever existed), and switch compaction
   to per-conversation batching. The backfill is unusually easy precisely
   because §2.1 means only one conversation has ever existed.

Step 3's backfill argument is worth noting: **the migration is simple today and
gets harder the moment `start_conversation()` is wired up.** Every day spent at
"everything is `'default'`" is a day the migration costs nothing.

---

## 6. Decisions needed from the owner

| # | Question | Why I cannot decide it |
|---|---|---|
| 1 | Does "clear" delete derived knowledge (episodes, triples, vectors) or only turns? | It is a product promise about privacy. "Clear" that keeps a summary is a different promise from one that does not. |
| 2 | Should the destructive action confirm, and what does the dialog say? | UX + legal tone. |
| 3 | Do we do option C now, or rename the button and defer? | Scheduling against a release. |
| 4 | What happens to derived knowledge with no provenance (option D)? | May require rethinking how knowledge is attributed — a larger design question. |

**Nothing has been changed.** `_clear_chat` is exactly as it was.
