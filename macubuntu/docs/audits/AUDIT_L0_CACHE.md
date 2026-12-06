# Audit: the L0 cache

**Read-only audit. No behaviour changed.** Findings ordered by severity, each
verified against the code, with the exact site.

---

## Summary

| # | Finding | Severity |
|---|---|---|
| 1 | L0 exact cache is **global** — it ignores conversation, so PR B's isolation does not extend to it | **high** |
| 2 | The on-disk exact cache has **no TTL and no eviction** — unbounded growth | **medium** |
| 3 | Two unrelated cache implementations share one name | **medium** |
| 4 | `req_id` at `router.py:2180` is the **telemetry** id, not the RY-06 request id | **medium** |
| 5 | `l0_cache.check()` reads a SQLite file on every non-matching prompt | low |
| 6 | `store_exact` is never called from production code | low |

---

## 1. The exact cache ignores the conversation — HIGH

`l0_cache.check()` looks up `l0_exact` by a key that is only the **normalised
prompt text**:

```python
norm_key = " ".join(text.strip().lower().split())
row = conn.execute("SELECT response FROM l0_exact WHERE key = ?", (norm_key,)).fetchone()
```

There is no conversation, user or session component. `L0Cache.make_key()` — the
in-memory variant — is explicit about it:

```python
def make_key(self, *, messages, gear="fast", model=""):
    parts = [f"gear={gear}", f"model={model}"]     # no conversation_id
```

**Why this matters now specifically:** PR B makes conversations real. A user who
starts a new conversation and asks the same thing in the *same words* is served
the exact SQLite-cached answer from the previous conversation — before scoping
is ever consulted, because `l0_cache.check(clean)` runs at `router.py:3803`,
ahead of any history read.

**For the L0 pattern table and math this is correct and desirable** — "what time
is it" and "2+2" have no conversational content. The defect is only the **exact
match** tier, which caches arbitrary user turns.

**Fix sketch:** key the exact tier on `conversation_id + prompt`, or restrict
`store_exact` to responses that carry no conversation-derived content. The
former is safer and cheaper. Until then, treat `l0_exact` as a cross-conversation
disclosure path — it is one row-key away from showing conversation B an answer
generated in conversation A.

---

## 2. Unbounded on-disk growth — MEDIUM

```python
def store_exact(prompt, response, *, db_path=None):
    conn.execute("CREATE TABLE IF NOT EXISTS l0_exact (key TEXT PRIMARY KEY, response TEXT NOT NULL)")
    conn.execute("INSERT OR REPLACE INTO l0_exact (key, response) VALUES (?, ?)", (key, response))
```

Measured: **50 stores → 51 rows, and the table has exactly two columns**
(`key`, `response`). No `created_at`, no `expires_at`, no `DELETE`.

Contrast the in-memory `L0Cache`, which is correctly bounded: `max_entries=512`
LRU with `ttl_seconds=300.0`. The two behave completely differently despite the
shared module name.

**Consequence:** `~/.local/share/celina/cache/l0_exact.db` grows for the life of
the install, and a response the user asked for once is served forever — including
after the underlying data changed.

---

## 3. Two caches, one name — MEDIUM

| | `L0Cache` (in-memory) | `check()`/`store_exact` (SQLite) |
|---|---|---|
| Storage | `OrderedDict` | `l0_exact.db` |
| Bounded | yes, 512 LRU | **no** |
| Expiry | 300s TTL | **none** |
| Used by | `router.py:2179` — model completions | `router.py:3803` — reflex answers |
| Key | sha256(messages+gear+model) | lowercased prompt |

They cache **different things** and are read at different points in `ask()`.
Anyone reasoning about "the L0 cache" will be wrong about half of it. The names
should diverge.

---

## 4. `req_id` is the telemetry id — MEDIUM

`router.py:2180`, inside the completion-cache path:

```python
req_id = getattr(trace, "trace_id", None) or f"req-{int(time.time() * 1000)}"
```

`trace.trace_id` is the **telemetry** W3C id (32-hex, `secrets.token_hex(16)`),
not `events.new_request_id()`. So `_log_resolved(..., request_id=req_id, ...)`
labels request telemetry with an id that will never match the event stream for
the same request.

The fallback is worse: `f"req-{int(time.time()*1000)}"` is **millisecond
collision-prone** and unrelated to both id spaces.

This is a live inconsistency RY-06 introduces by adding a second id space
without reconciling the first. It is the clearest single follow-up.

**Fix:** `req_id = events.current_request_id() or getattr(trace, "trace_id", None)`,
so the event id wins when inside a request.

---

## 5. SQLite read on the hot path — LOW

`check()` opens, `CREATE TABLE IF NOT EXISTS`, queries and closes for **every
prompt that misses the pattern table** — including every prompt that then goes
to a model. `CREATE TABLE IF NOT EXISTS` is a write-shaped statement executed on
every read.

Also: the `target.exists()` guard means the first call after install silently
skips the tier, while a later call creates the file.

---

## 6. `store_exact` has no production caller — LOW

Grepped: `store_exact(` appears only in `l0_cache.py` itself and in tests. So
nothing in the shipping path ever populates the exact cache. Combined with §2,
the cache is either empty (nothing to serve) or populated by something outside
this repo — worth confirming with the owner before changing its key, since a
migration would need to rewrite rows that may not exist.

---

## What this audit does **not** claim

- It does not claim L0 is unsafe today. With no `store_exact` caller (§6) the
  disclosure path in §1 is currently unreachable in production — it becomes
  reachable the moment anything calls `store_exact`, which is exactly what a
  future "cache frequent answers" change would do.
- It does not change any behaviour.

## Suggested order of work

1. §4 `req_id` — one line, removes a live inconsistency.
2. §1 key the exact tier on conversation — required before PR B's isolation can
   be described as complete.
3. §2 bounded growth + expiry.
4. §3 rename, §5 hot-path read, §6 confirm.
