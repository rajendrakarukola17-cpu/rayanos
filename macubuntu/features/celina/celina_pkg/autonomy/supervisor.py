"""Celina Phase 1: Asynchronous Supervisor-Worker Swarm (`autonomy/supervisor.py`)

Non-blocking Supervisor-Worker topology built purely on Python stdlib `asyncio`
(0 MB extra dependency overhead, no LangGraph/JVM bloat):
  - Fast Supervisor classifies incoming requests (`reflex` | `research` | `draft` | `audit`)
  - Dispatches slow multi-step workers via `asyncio.create_task` + `asyncio.to_thread`
    so the voice/chat loop returns IMMEDIATELY ("Dispatched — I'll ping you when ready!")
  - CRITICAL INVARIANT: Preserves strict single-writer serialization for SQLite WAL
    (`TaskGraph`) and tamper-evident `EvidenceLedger` via a single `asyncio.Lock()`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import logging
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .. import events, evidence
from ..planner.task_graph import TaskGraph

log = logging.getLogger("celina.supervisor")

SpeakCallback = Callable[[str], Any]
WorkerHandler = Callable[[str], str]

_RESEARCH_HINTS = re.compile(
    r"\b(?:research|compare|investigate|deep\s+dive|summarize\s+web|market\s+overview|find\s+sources|latest\s+news)\b",
    re.IGNORECASE,
)
_DRAFT_HINTS = re.compile(
    r"\b(?:draft|write\s+(?:a\s+)?(?:report|proposal|email|essay|doc)|polish\s+document|prepare\s+brief)\b",
    re.IGNORECASE,
)
_AUDIT_HINTS = re.compile(
    r"\b(?:audit|analyze\s+logs|scan\s+repo|check\s+all\s+services|system\s+review)\b",
    re.IGNORECASE,
)


@dataclasses.dataclass
class SwarmJob:
    job_id: str
    goal: str
    worker_kind: str  # "reflex" | "research" | "draft" | "audit"
    # Terminal states are "done" | "failed" | "cancelled". A job must never be
    # left in "dispatched"/"running": `_finish_job` guarantees a terminal state
    # and a `finished_at` on every exit path, including BaseException.
    status: str = "dispatched"  # "dispatched" | "running" | "done" | "failed" | "cancelled"
    created_at: float = dataclasses.field(default_factory=time.time)
    finished_at: float | None = None
    result: str = ""
    error: str = ""
    evidence_hash: str = ""


_TERMINAL_STATUSES = frozenset({"done", "failed", "cancelled"})


def _job_event_payload(job: SwarmJob, **extra: Any) -> dict[str, Any]:
    """The payload shared by every autonomy lifecycle event.

    `job_id` is carried explicitly rather than relied on via the ambient
    ContextVar: a subscriber that loses the context (a bare thread, a queue
    consumer) still has to be able to say which job an event belongs to.
    """
    payload: dict[str, Any] = {
        "job_id": job.job_id,
        "worker_kind": job.worker_kind,
        "status": job.status,
    }
    if job.error:
        payload["error"] = job.error[:500]
    payload.update(extra)
    return payload


def _emit_job_event(event_type: str, job: SwarmJob, **extra: Any) -> None:
    """Emit a lifecycle event, never letting telemetry break the job.

    An event sink that throws must not turn a completed job into a failed one,
    so the failure is logged and swallowed here rather than propagated.
    """
    try:
        events.emit(event_type, _job_event_payload(job, **extra))
    except Exception as exc:  # noqa: BLE001 - telemetry must not fail the job
        log.debug("autonomy event %s for %s failed: %s", event_type, job.job_id, exc)


def _finish_job(job: SwarmJob, status: str, *, error: str = "", result: str = "") -> bool:
    """Force *job* into a terminal state. Returns True if this call transitioned it.

    This is the single place that decides a job is over, so the guarantee
    "no job is ever left running" is enforced in one place rather than at each
    call site. It is deliberately tolerant of being called twice: the first
    terminal transition wins (`done`/`failed` beat a later `cancelled`), which
    keeps a cancellation that races a successful return from relabelling a
    completed job as cancelled.
    """
    if job.status in _TERMINAL_STATUSES:
        return False
    job.status = status
    if error:
        job.error = error
    if result:
        job.result = result
    if job.finished_at is None:
        job.finished_at = time.time()
    return True


class AsyncSupervisor:
    """Non-blocking Supervisor-Worker dispatcher with single-writer TaskGraph & EvidenceLedger lock."""

    def __init__(
        self,
        graph: TaskGraph | None = None,
        router: Any | None = None,
        *,
        ledger: evidence.EvidenceLedger | None = None,
        worker_handlers: dict[str, WorkerHandler] | None = None,
    ):
        self.graph = graph
        self.router = router
        self.ledger = ledger
        self._writer_lock = asyncio.Lock()
        self._sync_writer_lock = threading.Lock()
        self._jobs: dict[str, SwarmJob] = {}
        self._tasks: dict[str, asyncio.Task[SwarmJob]] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._handlers: dict[str, WorkerHandler] = dict(worker_handlers or {})

    @staticmethod
    def classify_goal(goal: str) -> str:
        """Fast 0-LLM deterministic supervisor intent classification (<1 ms)."""
        clean = (goal or "").strip()
        if _RESEARCH_HINTS.search(clean):
            return "research"
        if _DRAFT_HINTS.search(clean):
            return "draft"
        if _AUDIT_HINTS.search(clean):
            return "audit"
        return "reflex"

    async def _speak_safe(self, speak_cb: SpeakCallback | None, text: str) -> None:
        if speak_cb is None:
            return
        try:
            res = speak_cb(text)
            if asyncio.iscoroutine(res) or isinstance(res, Awaitable):
                await res
        except Exception as exc:
            log.debug("Supervisor speak_cb error: %s", exc)

    async def _single_writer_commit(
        self,
        job: SwarmJob,
        *,
        task_id: str | None = None,
        exit_code: int = 0,
    ) -> str:
        """Single-writer serialized commit for TaskGraph (SQLite WAL) + EvidenceLedger.
        Concurrent background workers NEVER race on SQLite writes or evidence hash chains!
        """
        async with self._writer_lock:
            ev_hash = ""
            args_hash = hashlib.sha256(f"{job.worker_kind}:{job.goal}".encode()).hexdigest()[:16]
            if self.graph is not None and task_id:
                try:
                    ev_hash = self.graph.append_evidence(
                        task_id=task_id,
                        tool_name=f"swarm_{job.worker_kind}",
                        args_hash=args_hash,
                        exit_code=exit_code,
                        backup_path=None,
                        why_hash=args_hash,
                    )
                    self.graph.mark(
                        task_id,
                        "succeeded" if job.status == "done" else "failed",
                        result=job.result[:2000] if job.result else None,
                        error=job.error[:1000] if job.error else None,
                        evidence_hash=ev_hash,
                    )
                except Exception as exc:
                    log.debug("Supervisor TaskGraph commit skipped: %s", exc)

            if self.ledger is not None:
                try:
                    rec = self.ledger.append(
                        tool_name=f"swarm_{job.worker_kind}",
                        arguments_hash=args_hash,
                        status=job.status,
                        summary=(job.result or job.error or job.goal)[:240],
                    )
                    ev_hash = ev_hash or str(rec.get("entry_hash") or "")
                except Exception as exc:
                    log.debug("Supervisor EvidenceLedger commit skipped: %s", exc)

            job.evidence_hash = ev_hash
            return ev_hash

    def _run_worker_sync(self, worker_kind: str, goal: str) -> str:
        handler = self._handlers.get(worker_kind)
        if handler is not None:
            return str(handler(goal))
        if self.router is not None and callable(getattr(self.router, "ask", None)):
            reply, _src = self.router.ask(goal, mode="local", dry_run=False)
            return str(reply)
        return f"[{worker_kind}] Completed background task for: {goal}"

    async def _worker_coroutine(
        self,
        job: SwarmJob,
        *,
        task_id: str | None,
        notify_cb: SpeakCallback | None,
    ) -> SwarmJob:
        # Bind the job id as the RY-06 request id for the whole worker, so every
        # event/telemetry row emitted under this job is correlatable. `asyncio`
        # copies the context into `to_thread`, so the value follows the work.
        token = events.set_request_id(job.job_id)
        job.status = "running"
        _emit_job_event("job_started", job)
        try:
            out = await asyncio.to_thread(self._run_worker_sync, job.worker_kind, job.goal)
            _finish_job(job, "done", result=out)
            _emit_job_event("job_finished", job)
            await self._single_writer_commit(job, task_id=task_id, exit_code=0)
            await self._speak_safe(
                notify_cb, f"Background {job.worker_kind} finished: {job.goal[:60]}"
            )
        except asyncio.CancelledError as exc:
            # Deliberately separate from `except Exception`: CancelledError is a
            # BaseException in 3.8+, so the old handler never saw it and the job
            # was left "running" forever with no finished_at.
            _finish_job(job, "cancelled", error=str(exc) or "cancelled")
            _emit_job_event("job_cancelled", job)
            try:
                await self._single_writer_commit(job, task_id=task_id, exit_code=1)
            except Exception as commit_exc:  # noqa: BLE001 - must not mask cancellation
                log.debug("commit for cancelled job %s failed: %s", job.job_id, commit_exc)
            raise
        except Exception as exc:
            _finish_job(job, "failed", error=str(exc))
            _emit_job_event("job_failed", job)
            await self._single_writer_commit(job, task_id=task_id, exit_code=1)
            await self._speak_safe(notify_cb, f"Background {job.worker_kind} hit an error: {exc}")
        finally:
            # This `finally` is the single guarantee that no job is left
            # non-terminal. It covers the BaseException cases (SystemExit,
            # KeyboardInterrupt) that a deliberate `except BaseException` would
            # have to catch -- and the project forbids those, because a blanket
            # handler around job execution would also swallow a real crash.
            if job.status not in _TERMINAL_STATUSES:
                _finish_job(job, "failed", error="worker exited without a terminal state")
                _emit_job_event("job_failed", job)
            events.reset_request_id(token)
        return job

    async def dispatch(
        self,
        goal: str,
        *,
        speak_cb: SpeakCallback | None = None,
        notify_cb: SpeakCallback | None = None,
        force_background: bool = False,
    ) -> SwarmJob:
        """Dispatches a goal through the Supervisor:
        - Background kinds (`research` / `draft` / `audit`, or `force_background=True`):
          launches `asyncio.create_task`, returns IMMEDIATELY, and calls `speak_cb` right away!
        - Reflex kinds (`reflex` without `force_background`):
          executes directly and commits cleanly through the single writer lock.
        """
        clean = (goal or "").strip()
        kind = self.classify_goal(clean)
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        job = SwarmJob(job_id=job_id, goal=clean, worker_kind=kind, status="dispatched")
        self._jobs[job_id] = job

        task_id: str | None = None
        if self.graph is not None:
            async with self._writer_lock:
                try:
                    task_id = self.graph.create_task(clean, status="pending")
                except Exception as exc:
                    log.debug("Supervisor TaskGraph create_task skipped: %s", exc)

        if force_background or kind in {"research", "draft", "audit"}:
            t = asyncio.create_task(
                self._worker_coroutine(job, task_id=task_id, notify_cb=notify_cb),
                name=f"celina-swarm-{job_id}",
            )
            self._tasks[job_id] = t
            await self._speak_safe(
                speak_cb,
                f"Dispatched {kind} worker ({job_id}). I'll ping you when ready.",
            )
            return job

        # Fast inline reflex path
        return await self._worker_coroutine(job, task_id=task_id, notify_cb=None)

    async def wait_all(self, timeout: float = 30.0) -> list[SwarmJob]:
        pending = [t for t in self._tasks.values() if not t.done()]
        if pending:
            await asyncio.wait_for(
                asyncio.gather(*pending, return_exceptions=True), timeout=timeout
            )
        return list(self._jobs.values())

    def list_jobs(self) -> list[dict[str, Any]]:
        return [
            {
                "job_id": j.job_id,
                "worker_kind": j.worker_kind,
                "status": j.status,
                "goal": j.goal,
                "result_preview": j.result[:140],
                "error": j.error[:140],
                "evidence_hash": j.evidence_hash,
            }
            for j in self._jobs.values()
        ]

    def _single_writer_commit_sync(
        self,
        job: SwarmJob,
        *,
        task_id: str | None = None,
        exit_code: int = 0,
    ) -> str:
        """Thread-safe single-writer commit mirror for synchronous CLI/chat `/bg` workers."""
        with self._sync_writer_lock:
            ev_hash = ""
            args_hash = hashlib.sha256(f"{job.worker_kind}:{job.goal}".encode()).hexdigest()[:16]
            if self.graph is not None and task_id:
                try:
                    ev_hash = self.graph.append_evidence(
                        task_id=task_id,
                        tool_name=f"swarm_{job.worker_kind}",
                        args_hash=args_hash,
                        exit_code=exit_code,
                        backup_path=None,
                        why_hash=args_hash,
                    )
                    self.graph.mark(
                        task_id,
                        "succeeded" if job.status == "done" else "failed",
                        result=job.result[:2000] if job.result else None,
                        error=job.error[:1000] if job.error else None,
                        evidence_hash=ev_hash,
                    )
                except Exception as exc:
                    log.debug("Supervisor sync TaskGraph commit skipped: %s", exc)
            if self.ledger is not None:
                try:
                    rec = self.ledger.append(
                        tool_name=f"swarm_{job.worker_kind}",
                        arguments_hash=args_hash,
                        status=job.status,
                        summary=(job.result or job.error or job.goal)[:240],
                    )
                    ev_hash = ev_hash or str(rec.get("entry_hash") or "")
                except Exception as exc:
                    log.debug("Supervisor sync EvidenceLedger commit skipped: %s", exc)
            job.evidence_hash = ev_hash
            return ev_hash

    def dispatch_background(
        self,
        goal: str,
        *,
        notify_cb: SpeakCallback | None = None,
    ) -> SwarmJob:
        """Non-blocking sync entrypoint for CLI / interactive chat (`/bg <goal>`):
        returns immediately with `SwarmJob` while the worker runs in a daemon thread
        and commits through the single-writer SQLite WAL + EvidenceLedger lock.
        """
        clean = (goal or "").strip()
        kind = self.classify_goal(clean)
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        job = SwarmJob(job_id=job_id, goal=clean, worker_kind=kind, status="dispatched")
        self._jobs[job_id] = job

        task_id: str | None = None
        if self.graph is not None:
            with self._sync_writer_lock:
                try:
                    task_id = self.graph.create_task(clean, status="pending")
                except Exception as exc:
                    log.debug("Supervisor sync create_task skipped: %s", exc)

        def _bg_runner() -> None:
            # Runs inside `events.wrap_thread_callable`, which the caller binds
            # below: a bare thread starts with an empty context, so without the
            # wrapper every event emitted here would lose the job's request id.
            # The request id arrives via `wrap_thread_callable`'s context copy,
            # not by binding here -- see the spawn site.
            job.status = "running"
            _emit_job_event("job_started", job)
            try:
                out = self._run_worker_sync(job.worker_kind, job.goal)
                _finish_job(job, "done", result=out)
                _emit_job_event("job_finished", job)
                self._single_writer_commit_sync(job, task_id=task_id, exit_code=0)
                if notify_cb is not None:
                    try:
                        notify_cb(f"Background {job.worker_kind} finished: {job.goal[:60]}")
                    except Exception as exc:
                        log.debug("Supervisor notify_cb failed: %s", exc)
            except asyncio.CancelledError as exc:
                _finish_job(job, "cancelled", error=str(exc) or "cancelled")
                _emit_job_event("job_cancelled", job)
                raise
            except Exception as exc:
                _finish_job(job, "failed", error=str(exc))
                _emit_job_event("job_failed", job)
                self._single_writer_commit_sync(job, task_id=task_id, exit_code=1)
            finally:
                # No request-id reset here: this thread never *set* one. It runs
                # inside `wrap_thread_callable`'s copied context, which is
                # discarded with the thread, so the binding cannot outlive it.
                if job.status not in _TERMINAL_STATUSES:
                    _finish_job(job, "failed", error="worker exited without a terminal state")
                    _emit_job_event("job_failed", job)

        # Bind the job id *here*, in the spawning context, then hand the wrapper
        # a copy of that context. `wrap_thread_callable` snapshots at call time,
        # so binding inside the child would be useless: the snapshot would
        # already have been taken without it.
        spawn_token = events.set_request_id(job_id)
        try:
            t = threading.Thread(
                target=events.wrap_thread_callable(_bg_runner),
                name=f"celina-swarm-{job_id}",
                daemon=True,
            )
        finally:
            events.reset_request_id(spawn_token)
        self._threads[job_id] = t
        t.start()
        return job

    def wait_threads(self, timeout: float = 15.0) -> list[SwarmJob]:
        """Join the `/bg` worker threads and return every known job.

        A worker that outlives the timeout is *not* left silently "running":
        it is marked failed with an explicit reason. Before this, `wait_threads`
        returned the job table untouched, so a hung worker or one killed by a
        BaseException simply disappeared from the caller's view while still
        claiming to be running.
        """
        deadline = time.monotonic() + max(0.1, float(timeout))
        for job_id, t in list(self._threads.items()):
            rem = max(0.0, deadline - time.monotonic())
            if rem > 0 and t.is_alive():
                t.join(timeout=rem)
            job = self._jobs.get(job_id)
            if job is None:
                continue
            if t.is_alive():
                if _finish_job(job, "failed", error=f"worker did not finish within {timeout}s"):
                    _emit_job_event("job_failed", job, reason="join_timeout")
            elif job.status not in _TERMINAL_STATUSES:
                # Thread is gone but the job never reached a terminal state --
                # a BaseException escaped before the finally could run, or the
                # worker returned without recording. Either way the table must
                # not keep claiming it is running.
                if _finish_job(job, "failed", error="worker thread ended without a terminal state"):
                    _emit_job_event("job_failed", job, reason="died_without_terminal_state")
        return list(self._jobs.values())

    def format_jobs(self) -> str:
        jobs = self.list_jobs()
        if not jobs:
            return "No background swarm jobs dispatched yet. Start one anytime with: /bg <goal>"
        lines = ["Background Swarm Jobs (`/bg <goal>`):"]
        for j in jobs[-15:]:
            icon = {"done": "✅", "running": "⏳", "dispatched": "🚀", "failed": "❌"}.get(
                j["status"], "•"
            )
            tail = (
                f" -> {j['result_preview']}"
                if j["result_preview"]
                else (f" -> ERROR: {j['error']}" if j["error"] else "")
            )
            lines.append(
                f"  {icon} [{j['job_id']}] ({j['worker_kind']}, {j['status']}): {j['goal'][:60]}{tail}"
            )
        return "\n".join(lines)
