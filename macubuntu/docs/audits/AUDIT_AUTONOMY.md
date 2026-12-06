# Audit: the autonomy subsystem

**Read-only audit. No behaviour changed.** Scope: `celina_pkg/autonomy/`.

---

## Summary

| # | Finding | Severity |
|---|---|---|
| 1 | Autonomy emits **zero** pipeline events — invisible to the event stream | **high** |
| 2 | `AutonomyEngine` bypasses `ask()`, so it gets no request id | **high** |
| 3 | `_bg_runner` runs in a bare thread with no context (see RY-06 audit) | **medium** |
| 4 | Job failures are recorded on the job object but published nowhere | **medium** |
| 5 | `wait_threads` has no aggregate failure surface | low |
| 6 | Job ids (`job-XXXXXXXX`) are 32 bits of entropy and never validated | low |

---

## 1. Zero events from autonomy — HIGH

```
$ grep -rc "events.emit" features/celina/celina_pkg/autonomy/
0
```

Across the **entire** `autonomy/` package there is not one `events.emit`. The
dashboard, the JSONL mirror, and every subscriber are blind to autonomy work.

Everything an operator can see comes from `Supervisor.list_jobs()`, an in-memory
`dict` that dies with the process:

```python
def list_jobs(self):
    return [{"job_id": j.job_id, "worker_kind": j.worker_kind, "status": j.status, ...}
            for j in self._jobs.values()]
```

**Consequence:** a background swarm job can start and fail and leave no trace in
`events.jsonl`. RY-06's guarantee — "every event carries a request id" — is
vacuously true for autonomy because there are no events at all. That is worse
than a missing id: there is nothing to correlate.

---

## 2. `AutonomyEngine` bypasses `ask()` — HIGH

`autonomy/engine.py:347`:

```python
decision = self.router.route_for_autonomy(...)
```

`_trace_pipeline` decorates `ask()` only (`router.py:3243`). `route_for_autonomy`
is a plain method. So this path:

- never mints a `request_id`;
- never emits `pipeline.start` / `pipeline.complete`;
- never binds the ContextVar.

Recorded in `macubuntu/docs/RY06_COVERAGE_AUDIT.md` §5. Repeating it here
because it is the *root cause* of §1: autonomy cannot emit correlated events
until something mints an id for the job.

**The natural key already exists.** `supervisor.py:201` mints
`job_id = f"job-{uuid.uuid4().hex[:8]}"`. That is the autonomy equivalent of a
request id, and it is already threaded through the thread name
(`celina-swarm-{job_id}`), the job record and `list_jobs()`. It is simply never
bound to a context or emitted.

**Fix sketch:** at job dispatch,
`token = events.set_request_id(job.job_id)`, wrap `_bg_runner` with
`events.wrap_thread_callable`, emit `pipeline.start`/`pipeline.complete` with
`{"job_id": ...}` in the payload, and reset in a `finally`. The id would then be
`job-XXXXXXXX` rather than a uuid, which is better — it is human-readable and
matches what `list_jobs()` already reports.

---

## 3. `_bg_runner` runs in a bare thread — MEDIUM

```python
def _bg_runner() -> None:
    job.status = "running"
    ...

t = threading.Thread(target=_bg_runner, name=f"celina-swarm-{job_id}", daemon=True)
```

Not wrapped, so even if the dispatch site above binds an id, the child starts in
an empty context and would lose it. This is one of the 20+ sites in
`macubuntu/docs/RY06_COVERAGE_AUDIT.md` §7, listed there as "child emits
nothing, so acceptable **today**". Fixing §1 makes it not-today.

The one-line form, once §1 is done:

```python
t = threading.Thread(target=events.wrap_thread_callable(_bg_runner), ...)
```

---

## 4. Failures are recorded but not published — MEDIUM

```python
except Exception as exc:
    job.error = str(exc)
    job.status = "failed"
    job.finished_at = time.time()
    self._single_writer_commit_sync(job, task_id=task_id, exit_code=1)
```

The failure reaches durable storage via `_single_writer_commit_sync` (good) and
the in-memory job (good), but nothing emits it. Contrast the router, which emits
`pipeline.complete` with `resolved_at="error"` on the exception path.

Note also: `except Exception` only. A `BaseException` (cancellation,
KeyboardInterrupt) leaves the job stuck at `status="running"` with no
`finished_at` and no commit — a permanently "running" job. The same class of
bug RY-06 fixed for stages via `finally`.

---

## 5. `wait_threads` has no failure surface — LOW

```python
def wait_threads(self, timeout=15.0):
    for t in list(self._threads.values()):
        rem = max(0.0, deadline - time.monotonic())
        if rem > 0 and t.is_alive():
            ...
```

It waits and returns; it does not report which threads timed out or which jobs
failed. A caller gets a list of jobs and has to inspect each `status` itself.
Fine for an internal API, poor for a supervisor.

---

## 6. Job ids are 8 hex chars — LOW

`uuid.uuid4().hex[:8]` is 32 bits. At 10k jobs the birthday collision probability
is ~1%. `self._jobs[job_id] = job` would silently **overwrite** a live job on
collision, and `_threads[job_id]` likewise.

Low impact at current volumes, but the id is also the correlation key proposed in
§2, so collisions would merge two jobs' event streams. Use the full uuid.

---

## What this audit does **not** claim

- It does not claim autonomy is broken. Jobs dispatch, run, commit and report
  correctly.
- It does not claim the router is wrong to exclude autonomy from `ask()`.
  Autonomy work is legitimately not an interactive request.
- It changes no behaviour.

## Suggested order

1. §2/§3 bind `job_id` to the context and wrap `_bg_runner` — the enabling change.
2. §1 emit `pipeline.start`/`complete` per job with `job_id` in the payload.
3. §4 emit on failure + `finally` instead of `except Exception`.
4. §6 full uuid.
5. §5 aggregate failure surface.
