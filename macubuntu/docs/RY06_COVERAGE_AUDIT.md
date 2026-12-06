# RY-06 coverage audit — what carries a request ID and what does not

**Status: RY-06 is FIXED for pipeline events, and PARTIAL everywhere else.**

This is the honest boundary. The event stream is covered end to end; three
adjacent subsystems are not, and are listed below with the reason each one is a
real gap rather than a formality.

| Subsystem | Request ID? | Status |
|---|---|---|
| **Pipeline events** (`events.emit`) | **yes, end to end** | **FIXED** |
| Events emitted from worker threads | **yes**, via `wrap_thread_callable` | **FIXED** |
| Event mirror on disk (`events.jsonl`) | **yes** (stamped before queueing) | **FIXED** |
| Telemetry spans / traces | **no** — separate W3C `trace_id` | **PARTIAL** |
| `/why` receipts | **no** — has its own `trace_id` argument | **PARTIAL** |
| Subprocess calls | **no** — 154 call sites | **PARTIAL** |
| Autonomy engine | **no** — runs outside `_trace_pipeline` | **PARTIAL** |
| SQLite writes | **no** | **PARTIAL** |
| L0 cache hits | n/a — no work to attribute | OK |

---

## 1. FIXED — pipeline events

`events.emit()` stamps `event["request_id"]` at the **top level** (not inside
`payload`, which is what tests and the dashboard shape-match on). The id is a
`ContextVar`, minted once per request by `_trace_pipeline`, exposed as
`router.last_request_id`, and released in a `finally`.

Covered by `tests/test_ry06_request_id_and_stage_completion.py`:
one id per request, start/complete agreement, no id outside a request, release
after the request, 50 concurrent requests isolated.

### Worker threads — the subtle one

`threading.Thread(target=...)` and `ThreadPoolExecutor.submit()` run their
target in a **fresh, empty** context, not a copy of the spawner's. A ContextVar
set in the request thread is therefore invisible in the child, and any event it
emits is unstamped. Verified directly:
`test_without_copy_the_id_is_lost` asserts a plain thread sees `None`.

Fixed with `events.wrap_thread_callable()`, which takes `copy_context()` at
**spawn time** in the spawning thread and runs the target inside it.

Spawn sites in `router.py` — all now wrapped:

| Line | Site | Wrapped |
|---|---|---|
| `_ping` warm-up thread | fire-and-forget Ollama keep-alive | **yes** |
| ensemble `ThreadPoolExecutor` | provider fan-out in `_call_provider_chat` | **yes**, one copy per subtask |

Neither child emits events **today** — `_ping` catches and discards, and
`_call_provider_chat` emits nothing. So this is defence against the next edit
rather than a fix for a live leak. It is worth having because the failure is
silent: an event added inside `_call_provider_chat` tomorrow would simply be
missing a field, and nothing would fail.

### Why not "just wrap everything"

There are 20+ thread spawns across `celina_pkg` (`autonomy/supervisor.py`,
`island_ui.py`, `capability_bus.py`, `ios_ancs.py`, `approval_broker_daemon.py`,
`approval_worker.py`, `causal_debate.py`, `events.py`). **None of their child
threads call `events.emit`** — verified by grepping each module. Wrapping them
all would be untested code guarding a path that cannot currently be taken.
They are listed in §7 so a future edit that *does* add an emit there knows to
wrap it.

---

## 2. PARTIAL — telemetry spans and traces

`telemetry.py` implements W3C TraceContext: a 32-hex `trace_id` and 16-hex
`span_id` per span. It is a **parallel, independent** identifier space from the
event `request_id`:

- `router.py:2706` and `router.py:2797` call `telemetry.new_trace_id()`, minting
  a **fresh trace** per receipt write rather than reusing the request's id.
- `telemetry.new_trace_id()` is `secrets.token_hex(16)` — unrelated to
  `events.new_request_id()`, which is `uuid4().hex`.
- The `@telemetry.agent_span` decorator on `route_for_autonomy` opens a trace
  with no reference to the request that caused it.

**Consequence:** an operator holding an event log cannot join it to the span
store. Given one `request_id` they cannot find the spans; given one `trace_id`
they cannot find the events. The two must be correlated by timestamp, which is
the same failure mode RY-06 just removed from the event stream.

**Not fixed here** because it is a schema change to a durable table
(`spans`, `traces`, `receipts`) with an existing writer and existing readers.
Doing it in this PR would be an unreviewed data migration. It is the natural
next step and is scoped below.

**Fix sketch:** carry `request_id` as a column on `traces` (nullable, so old
rows stay valid), set it from `_pipeline_result`/the ContextVar in
`_trace_pipeline`, and have `new_trace_id()` accept the request id rather than
minting blind.

---

## 3. PARTIAL — `/why` receipts

`telemetry.save_why_receipt()` takes an explicit `trace_id` parameter. Every
caller passes `telemetry.new_trace_id()` — a **newly minted** trace that does
not match the request it is recording and does not match any other receipt from
the same request.

So the receipts a user sees from `/why` are attributable to a trace that
contains nothing else. Same join problem as §2, and it is the user-visible one:
`/why` is the accountability surface.

`router.py` also maintains `TurnTrace` (`self.last_trace`), which is a
per-router attribute, **not** protected by a lock and **overwritten by the next
turn**. Two concurrent requests on one router will race on `last_trace`, so
`/why` can report the other request's trace. This is a pre-existing bug that
the request id makes fixable: key the trace by request id instead of holding
one mutable attribute.

---

## 4. PARTIAL — subprocess calls

154 `subprocess.run` / `Popen` / `check_output` call sites in `celina_pkg`
(excluding tests). None inherits the request id **automatically**:

- A child process is a **separate address space**. It cannot read a Python
  `ContextVar`, no matter how the parent is written.
- Propagating it requires threading an environment variable
  (e.g. `CELINA_REQUEST_ID`) through each `subprocess.run(env=...)` call.
- None of the 154 sites currently do this.

**In `router.py` specifically**, the two subprocess calls are the approval
dialogs (`_terminal_approval`, `_terminal_privacy_consent`, both `zenity`).
Neither emits events, and both are **synchronous and blocking**, so no event can
interleave while they run. They need the id only if the approval itself should
be recorded against the request — which is a product decision, not a defect.

**Not fixed here**: adding `env=` to 154 sites is a wide, mechanical change that
would need its own review, and most of those processes never emit events.

---

## 5. PARTIAL — autonomy engine

`autonomy/engine.py:988` constructs a `CelinaRouter()` and drives
`route_for_autonomy` directly. That path does **not** go through `ask()`, so
`_trace_pipeline` never runs, no request id is minted, and any event it emits is
unstamped.

This is correct-by-omission rather than wrong: autonomy work is not a "request"
in the interactive sense. But it means "every event carries an id" is false
today — **autonomy events carry none**. Stated plainly rather than hidden.

**Fix sketch:** mint an id at the autonomy job entry (`supervisor.py:336` spawns
`celina-swarm-{job_id}`, so the job id is a natural correlation key) and bind it
around the job body.

---

## 6. PARTIAL — SQLite writes

Rows written to `conversations`, `episodes`, `knowledge_triples`,
`why_receipts` and the telemetry tables have **no request id column**. With PR B
in the same branch, `conversations` rows carry a `conversation_id`, which is a
different axis (which session) from which request wrote the row.

Not fixed: another durable schema change, same reasoning as §2.

---

## 7. Spawn sites that do not copy context, and why that is acceptable today

Every one of these was checked: **none of their child threads emit events.**

| Module | Spawn | Child emits? |
|---|---|---|
| `autonomy/supervisor.py:336` | swarm job runner | no |
| `approval_broker_daemon.py:216,237,290` | UI accept loop, workers | no |
| `approval_worker.py:129` | `ThreadPoolExecutor(max_workers=1)` | no |
| `capability_bus.py:393` | serve loop | no |
| `causal_debate.py:79` | `ThreadPoolExecutor(max_workers=2)` | no |
| `events.py:169` | **mirror writer** | emits nothing, but **receives already-stamped events** — see below |
| `ios_ancs.py:557` | bridge thread | no |
| `island_ui.py:843,891,903,929,947,1122,1401` | UI workers | no |

### The mirror writer is a special case, and it is correct

`_writer()` runs on a daemon thread with **no** request context. It does not
need one: `emit()` stamps the id onto the event dict **before** putting it on
`_mirror_queue`, so the writer only serialises a dict that already carries it.
Verified end to end — an event emitted under a request id appears in
`events.jsonl` with that id.

**The rule that follows:** anything passing events **by value** across a thread
boundary is fine; anything passing *work* across a thread boundary that will
call `emit()` itself must wrap with `copy_context`.

---

## Summary

- **FIXED**: the pipeline event stream, including worker threads and the disk
  mirror.
- **PARTIAL**: telemetry, receipts, subprocesses, autonomy, SQLite — each for a
  stated reason, each with a fix sketch, none silently claimed.
- **Not claimed**: that RY-06 is done everywhere. It is done for events.
