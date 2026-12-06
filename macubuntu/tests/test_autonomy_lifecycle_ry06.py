"""Autonomy lifecycle: terminal-state guarantee, cancellation, and RY-06 ids.

Three defects this pins, all measured against `c4e9569`:

1. **Zero `events.emit` in the whole autonomy package.** Nothing emitted, so a
   job could not be observed at all, let alone correlated to its request id.

2. **`except Exception` could not see `CancelledError`.** In 3.8+ `CancelledError`
   is a `BaseException`, so the handler never ran: the job stayed `"running"`
   forever with `finished_at is None`. `wait_threads()` then returned that lie
   to the caller.

3. **A bare thread lost the `ContextVar`.** `threading.Thread` starts in an empty
   context, so an event emitted from `_bg_runner` was unstamped.

The tests are written against the public surface (`dispatch_sync`, `wait_threads`)
plus the event stream, not against the private helpers, so a refactor that keeps
the contract still passes.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import pytest

from celina_pkg import events
from celina_pkg.autonomy import supervisor as sup


# --- event capture -----------------------------------------------------------
# `events.subscribe()` hands back an asyncio.Queue bound to a running loop, so
# the bus is exercised the way production uses it: a real subscriber, a real
# loop, and `call_soon_threadsafe` delivery across threads.


class _Collector:
    """Owns a loop in a dedicated thread and drains the real event bus."""

    def __init__(self) -> None:
        # The drain runs on its own loop thread while the test thread reads,
        # so every access to `events` is taken under a lock. Without it a test
        # can read a `list` mid-append and see a stale or torn view.
        self._mu = threading.Lock()
        self.loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._stop = threading.Event()
        self.events: list[dict[str, Any]] = []
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._ready.set()
        self.loop.run_forever()

    def __enter__(self) -> _Collector:
        self._thread.start()
        self._ready.wait(5)
        self._subscribed = threading.Event()
        self._drain_fut = asyncio.run_coroutine_threadsafe(self._drain(), self.loop)
        # Block until the queue actually exists on the loop, otherwise the first
        # emit races the subscription and is silently lost -- exactly the kind
        # of one-event-missing bug this file is meant to catch elsewhere.
        if not self._subscribed.wait(5):
            raise RuntimeError("event collector never subscribed")
        return self

    async def _drain(self) -> None:
        queue = events.subscribe()
        self._subscribed.set()
        try:
            while not self._stop.is_set():
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.05)
                except asyncio.TimeoutError:
                    continue
                with self._mu:
                    self.events.append(item)
        finally:
            events.unsubscribe(queue)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._mu:
            return list(self.events)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(predicate(e) for e in self.snapshot()):
                return True
            time.sleep(0.01)
        return False

    def of_type(self, event_type: str) -> list[dict[str, Any]]:
        return [e for e in self.snapshot() if e.get("type") == event_type]

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        time.sleep(0.15)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=5)


def _make_supervisor(monkeypatch, runner):
    """A supervisor whose worker is `runner`, with no graph or evidence I/O."""
    s = sup.AsyncSupervisor()
    s.graph = None
    monkeypatch.setattr(s, "_run_worker_sync", runner)
    monkeypatch.setattr(s, "_single_writer_commit_sync", lambda *a, **k: "")
    return s


# --- T2: terminal state and cancellation -------------------------------------


class TestTerminalStateGuarantee:
    def test_successful_job_ends_done_with_finished_at(self, monkeypatch):
        s = _make_supervisor(monkeypatch, lambda kind, goal: "the result")
        job = s.dispatch_background("research something")

        s.wait_threads(timeout=10)

        assert job.status == "done"
        assert job.finished_at is not None
        assert job.result == "the result"

    def test_failing_job_ends_failed_with_finished_at(self, monkeypatch):
        def boom(kind, goal):
            raise RuntimeError("worker exploded")

        s = _make_supervisor(monkeypatch, boom)
        job = s.dispatch_background("research something")

        s.wait_threads(timeout=10)

        assert job.status == "failed"
        assert job.finished_at is not None
        assert "worker exploded" in job.error

    def test_base_exception_still_leaves_a_terminal_state(self, monkeypatch):
        """The regression: `except Exception` missed BaseException entirely.

        A worker killed by SystemExit/KeyboardInterrupt used to leave the job
        `running` with no `finished_at`, so `wait_threads` reported a dead job as
        alive.
        """

        def die(kind, goal):
            raise SystemExit(3)

        s = _make_supervisor(monkeypatch, die)
        job = s.dispatch_background("research something")

        s.wait_threads(timeout=10)

        assert job.status in sup._TERMINAL_STATUSES, (
            f"job left in non-terminal state {job.status!r} after BaseException"
        )
        assert job.finished_at is not None
        # The terminal state is guaranteed by `finally`, which cannot name the
        # exception type without an `except BaseException` -- and the project
        # forbids those. Assert the guarantee, not the wording: what matters is
        # that the job is terminal, timestamped, and carries a reason.
        assert job.error, "a job killed by BaseException must record why"
        assert job.status == "failed"

    def test_a_hung_worker_is_marked_failed_by_wait_threads(self, monkeypatch):
        """No job may be reported as running after wait_threads returns."""
        release = threading.Event()

        def hang(kind, goal):
            release.wait(30)
            return "late"

        s = _make_supervisor(monkeypatch, hang)
        job = s.dispatch_background("research something")

        try:
            s.wait_threads(timeout=0.2)
            assert job.status == "failed", (
                f"hung job still reports {job.status!r}; wait_threads lied to the caller"
            )
            assert job.finished_at is not None
            assert "did not finish" in job.error
        finally:
            release.set()

    def test_finish_job_is_idempotent_and_first_terminal_state_wins(self):
        job = sup.SwarmJob(job_id="job-aaaaaaaa", goal="g", worker_kind="research")
        job.status = "running"

        assert sup._finish_job(job, "done", result="ok") is True
        assert job.status == "done"

        # A cancellation racing a success must not relabel a completed job.
        assert sup._finish_job(job, "cancelled", error="late cancel") is False
        assert job.status == "done"


class TestCancellation:
    def test_cancelled_async_job_is_marked_cancelled(self, monkeypatch):
        """`CancelledError` is a BaseException; `except Exception` never saw it."""
        started = threading.Event()

        def slow(kind, goal):
            started.set()
            time.sleep(0.5)
            return "done"

        s = sup.AsyncSupervisor()
        s.graph = None
        monkeypatch.setattr(s, "_run_worker_sync", slow)
        monkeypatch.setattr(s, "_single_writer_commit", _async_noop)
        monkeypatch.setattr(s, "_speak_safe", _async_noop)

        async def scenario():
            job = await s.dispatch("research something", force_background=True)
            task = s._tasks[job.job_id]
            await asyncio.to_thread(started.wait, 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return job

        job = asyncio.run(scenario())

        assert job.status == "cancelled", f"cancelled job reports {job.status!r}"
        assert job.finished_at is not None, "cancelled job has no finished_at"


async def _async_noop(*args: Any, **kwargs: Any) -> None:
    return None


# --- T1: events.emit + request id --------------------------------------------


class TestLifecycleEvents:
    def test_sync_job_emits_started_and_finished(self, monkeypatch):
        s = _make_supervisor(monkeypatch, lambda kind, goal: "ok")
        with _Collector() as col:
            job = s.dispatch_background("research something")
            s.wait_threads(timeout=10)
            assert col.wait_for(lambda e: e.get("type") == "job_finished", timeout=5)

        finished = col.of_type("job_finished")
        assert finished, "no job_finished event was emitted"
        assert finished[0]["payload"]["job_id"] == job.job_id
        assert col.of_type("job_started"), "no job_started event was emitted"

    def test_failed_job_emits_job_failed(self, monkeypatch):
        def boom(kind, goal):
            raise RuntimeError("nope")

        s = _make_supervisor(monkeypatch, boom)
        with _Collector() as col:
            s.dispatch_background("research something")
            s.wait_threads(timeout=10)
            assert col.wait_for(lambda e: e.get("type") == "job_failed", timeout=5)

        failed = col.of_type("job_failed")
        assert failed[0]["payload"]["job_id"]
        assert "nope" in failed[0]["payload"]["error"]

    def test_events_from_the_worker_thread_carry_the_job_request_id(self, monkeypatch):
        """The ContextVar must survive the hop into `_bg_runner`.

        A bare `threading.Thread` starts with an empty context, so without
        `wrap_thread_callable` this event arrives unstamped.
        """
        seen: list[str | None] = []

        def runner(kind, goal):
            # This is what the real worker does implicitly when it emits.
            seen.append(events.current_request_id())
            events.emit("worker_probe", {"job_id": "inline"})
            return "ok"

        s = _make_supervisor(monkeypatch, runner)
        with _Collector() as col:
            job = s.dispatch_background("research something")
            s.wait_threads(timeout=10)
            assert col.wait_for(lambda e: e.get("type") == "worker_probe", timeout=5)

        probe = col.of_type("worker_probe")[0]
        assert probe.get("request_id") == job.job_id, (
            f"event from the worker thread carried {probe.get('request_id')!r}, "
            f"expected {job.job_id!r}"
        )
        assert seen and seen[0] == job.job_id, (
            f"current_request_id() inside the worker was {seen}, expected {job.job_id}"
        )

    def test_every_job_event_carries_the_job_id(self, monkeypatch):
        s = _make_supervisor(monkeypatch, lambda kind, goal: "ok")
        with _Collector() as col:
            job = s.dispatch_background("research something")
            s.wait_threads(timeout=10)
            assert col.wait_for(lambda e: e.get("type") == "job_finished", timeout=5)

        job_events = [e for e in col.events if e.get("type", "").startswith("job_")]
        assert len(job_events) >= 2
        for e in job_events:
            assert e["request_id"] == job.job_id
            assert e["payload"]["job_id"] == job.job_id

    def test_request_id_does_not_leak_into_the_caller_context(self, monkeypatch):
        """Binding at spawn time must be undone, or the caller inherits it."""
        s = _make_supervisor(monkeypatch, lambda kind, goal: "ok")
        before = events.current_request_id()
        s.dispatch_background("research something")
        after = events.current_request_id()
        s.wait_threads(timeout=10)

        assert before == after, (
            f"dispatch_sync changed the caller's request id: {before!r} -> {after!r}"
        )


class TestEngineBindsRequestId:
    def test_step_binds_the_task_id_as_request_id(self, monkeypatch):
        """`route_for_autonomy` used to run with no request id in context at all."""
        from celina_pkg.autonomy import engine as eng

        captured: dict[str, Any] = {}

        class _Graph:
            def next_runnable(self, state=None):
                return {"id": "task-1234", "goal": "do a thing"}

            def advance_control_nodes(self, state=None):
                return None

        e = object.__new__(eng.AutonomyEngine)
        e.graph = _Graph()

        def fake_execute(task, state=None):
            captured["rid"] = events.current_request_id()
            return None

        monkeypatch.setattr(e, "_execute_one", fake_execute, raising=False)

        result = e.step()

        assert result == "task-1234"
        assert captured["rid"] == "task-1234", (
            f"task executed with request id {captured.get('rid')!r}, expected 'task-1234'"
        )

    def test_step_emits_task_lifecycle_events(self, monkeypatch):
        from celina_pkg.autonomy import engine as eng

        class _Graph:
            def next_runnable(self, state=None):
                return {"id": "task-abcd", "goal": "do a thing"}

            def advance_control_nodes(self, state=None):
                return None

        e = object.__new__(eng.AutonomyEngine)
        e.graph = _Graph()
        monkeypatch.setattr(e, "_execute_one", lambda t, state=None: None, raising=False)

        with _Collector() as col:
            e.step()
            assert col.wait_for(lambda x: x.get("type") == "task_finished", timeout=5)

        started = col.of_type("task_started")
        assert started and started[0]["payload"]["task_id"] == "task-abcd"
        assert started[0].get("request_id") == "task-abcd"

    def test_request_id_is_reset_after_a_task(self, monkeypatch):
        from celina_pkg.autonomy import engine as eng

        class _Graph:
            def next_runnable(self, state=None):
                return {"id": "task-xyz", "goal": "g"}

            def advance_control_nodes(self, state=None):
                return None

        e = object.__new__(eng.AutonomyEngine)
        e.graph = _Graph()
        monkeypatch.setattr(e, "_execute_one", lambda t, state=None: None, raising=False)

        before = events.current_request_id()
        e.step()
        assert events.current_request_id() == before, "step() leaked the task request id"
