# Audit: SQLite usage

**Read-only audit. No behaviour changed.** Scope: `macubuntu/features/`,
64 `sqlite3.connect()` sites (excluding tests).

---

## Summary

| # | Finding | Severity |
|---|---|---|
| 1 | 7 modules open SQLite **without WAL** — lock contention under the thread fan-out PR C made safer | **high** |
| 2 | `MemoryDB` is the only long-lived store; everything else opens per call | **medium** |
| 3 | No request/conversation id on any row | **medium** |
| 4 | Two databases share the name "cache" (`cache.py`, `l0_exact.db`) | low |
| 5 | `check_same_thread=False` used once, deliberately, with a lock | OK |

---

## 1. Seven modules open SQLite without WAL — HIGH

SQLite's default `journal_mode=DELETE` takes an exclusive lock for the duration
of a write. WAL allows readers during a write. Most of the tree gets this right:

```
cache.py            journal_mode=WAL, timeout=4.0, check_same_thread=False
bitemporal_kg.py    journal_mode=WAL
gear0_brain.py      journal_mode=WAL
gear0_contacts.py   journal_mode=WAL
gear0_context.py    journal_mode=WAL
gear0_graph.py      journal_mode=WAL
gear0_ledger.py     journal_mode=WAL
gear0_lists.py      journal_mode=WAL
gear0_memory.py     journal_mode=WAL
```

**These do not:**

| Module | `connect()` | WAL |
|---|---|---|
| `app_intents.py` | 1 | **no** |
| `db_migration.py` | 1 | **no** |
| `gear0.py` | 2 | **no** |
| `l0_cache.py` | 2 | **no** |
| `store.py` | 2 | **no** |
| `state_ops.py` | 1 | **no** |
| `tools/bench_latency.py` | 1 | **no** (benchmark) |

Also none of them pass an explicit `timeout=`. SQLite's default is **5 seconds**,
after which it raises `database is locked`. Under the `ThreadPoolExecutor` fan-out
in `router.py` (provider ensemble) and the ISLAND UI worker threads, a write in
one thread can block a read in another for the full timeout.

**This is the finding that matters**, because PR C just made thread fan-out
explicit and correct. The thread-coordination fix makes it *safer* to run these
in parallel, which makes contention here more likely, not less.

**Fix sketch:** one shared `_connect(path)` helper that sets WAL, `busy_timeout`
and `synchronous=NORMAL`; route the seven modules through it. Small, mechanical,
testable.

---

## 2. Connection lifecycle is inconsistent — MEDIUM

`MemoryDB` (the conversation store) holds one connection for the object's life
and guards it with a `threading.Lock`. Everything else opens and closes per call:

```python
conn = sqlite3.connect(str(target))
try:
    ...
finally:
    conn.close()
```

That is correct for correctness and wrong for throughput: a per-call
`CREATE TABLE IF NOT EXISTS` (§5 of the L0 audit) is a schema write on a read
path, repeated at call frequency.

There are **51** references to the memory DB across `celina_pkg/*.py`, and
`memory.get_db()` is the singleton accessor. It is the only long-lived store and
the only one with a lock.

---

## 3. No request or conversation id on any row — MEDIUM

Already recorded in `macubuntu/docs/RY06_COVERAGE_AUDIT.md` §6. Restated here for
completeness: `conversations` gains `conversation_id` from PR B, but no table
carries the request id that wrote the row. Joining a row to the event that
produced it is impossible without timestamps.

Not fixed: a durable schema migration with existing writers, which belongs in
its own reviewed change.

---

## 4. Two things called "cache" — LOW

- `cache.py` — `SmartCache`, WAL, `timeout=4.0`, bounded.
- `l0_cache.py` — `l0_exact.db`, no WAL, **unbounded** (see the L0 audit §2).

Different lifetime, different durability, different bounding. The overlapping
name is a trap.

---

## 5. What is fine

- `cache.py:172` uses `check_same_thread=False` **with** an explicit lock and a
  timeout. That is the correct shape for a shared connection.
- Every other per-call connection uses `try/finally: conn.close()`. No leaked
  handles found.
- `MemoryDB` takes `self._lock` around both reads and writes.
- No string-interpolated SQL was found in the audited connect sites; parameters
  are bound. (The `B608` class of finding was addressed separately on `main`.)

---

## What this audit does **not** claim

- It does not claim data loss or corruption. WAL absence causes contention and
  lock timeouts, not corruption.
- It does not claim the seven modules are hit concurrently today. It says they
  are **not configured to behave** if they are.
- It changes no behaviour.

## Suggested order

1. §1 shared `_connect` helper with WAL + `busy_timeout`. Mechanical, high value.
2. §4 rename `l0_exact.db`'s owner so "cache" means one thing.
3. §3 request-id column, as its own migration.
