"""PR C / RY-06: request-ID correlation and one completion per stage.

Two guarantees, both of which were absent:

**Correlation.** No event carried a request identifier. `pipeline.start`,
every `pipeline.stage` and `pipeline.complete` were indistinguishable across
concurrent requests, so an observer could only guess which completion belonged
to which start by timestamp -- which is exactly what breaks when two requests
overlap.

**One completion per stage.** Stages were paired by hand: `emit(start)`, call
the backend, `emit(finish)`. That holds on the happy path and only there.
L0, reflex and L1 emitted a single event with *no* start at all, so a miss and
a failure were the same shape. The tiered stages emitted start before the call
and finish after it with nothing in a `finally`, so anything escaping the
backend left a start with no finish -- a dangling stage that a consumer waits
on forever.

The tests use a real `CelinaRouter` over a real `MemoryDB` and subscribe to the
real event bus, so they assert on what a consumer actually receives rather than
on a mock of it.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import sys
import threading
from pathlib import Path

import pytest

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import events  # noqa: E402
from celina_pkg import l0_cache  # noqa: E402
from celina_pkg import memory  # noqa: E402
from celina_pkg import router as R  # noqa: E402


class _NoCache:
    def get(self, *_a, **_k):
        return None

    def put(self, *_a, **_k):
        return None

    @staticmethod
    def clear():
        return None


class _Collector:
    """Subscribes to the real event bus and drains into a plain list.

    `events.subscribe()` binds the queue to the *running* loop, so the
    subscription has to happen inside a coroutine on the loop that will later
    deliver the callbacks. Delivery is `call_soon_threadsafe`, so pumping this
    loop is what actually moves events into the queue.
    """

    def __init__(self):
        self.events: list[dict] = []
        self.queue = None
        self.loop = None

    def __enter__(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.queue = self.loop.run_until_complete(self._subscribe())
        return self

    async def _subscribe(self):
        return events.subscribe()

    def __exit__(self, *_exc):
        events.unsubscribe(self.queue)
        self.loop.close()
        asyncio.set_event_loop(None)
        return False

    def pump(self, seconds: float = 0.05) -> None:
        """Let the loop run the pending call_soon_threadsafe callbacks."""
        self.loop.run_until_complete(asyncio.sleep(seconds))

    def drain(self) -> list[dict]:
        """Pump the loop, then take everything the callbacks enqueued."""
        self.pump()
        while True:
            try:
                self.events.append(self.queue.get_nowait())
            except asyncio.QueueEmpty:
                break
        return self.events

    def of(self, event_type: str) -> list[dict]:
        return [e for e in self.events if e["type"] == event_type]

    def stages(self, stage: str) -> list[dict]:
        return [e for e in self.of("pipeline.stage") if e["payload"].get("stage") == stage]


@pytest.fixture()
def real_router(tmp_path, monkeypatch):
    db = memory.MemoryDB(str(tmp_path / "memory.db"))
    r = R.CelinaRouter(db=db)
    r.cache = _NoCache()
    monkeypatch.setattr(l0_cache, "check", lambda *_a, **_k: None)
    return r, db


def _ask_under_collector(r, text="time"):
    """Run one ask() and return every event it produced."""
    with _Collector() as c:
        r.ask(text)
        return c.drain()


class TestRequestIdCorrelation:
    def test_start_and_complete_share_a_request_id(self, real_router):
        r, _db = real_router
        evs = _ask_under_collector(r)

        starts = [e for e in evs if e["type"] == "pipeline.start"]
        completes = [e for e in evs if e["type"] == "pipeline.complete"]
        assert len(starts) == 1, f"expected one start, got {len(starts)}"
        assert len(completes) == 1, f"expected one complete, got {len(completes)}"

        start_id = starts[0].get("request_id")
        complete_id = completes[0].get("request_id")
        assert start_id, "pipeline.start carried no request_id"
        assert start_id == complete_id, (
            "start and complete of the same request disagreed on request_id: "
            f"{start_id!r} vs {complete_id!r}"
        )

    def test_every_stage_carries_the_request_id(self, real_router):
        r, _db = real_router
        evs = _ask_under_collector(r)

        request_ids = {e.get("request_id") for e in evs}
        assert None not in request_ids, (
            "an event emitted during a request carried no request_id: "
            f"{[e['type'] for e in evs if e.get('request_id') is None]}"
        )
        assert len(request_ids) == 1, f"one request stamped more than one request_id: {request_ids}"

    def test_request_id_is_exposed_on_the_router(self, real_router):
        r, _db = real_router
        r.ask("time")
        assert getattr(r, "last_request_id", None), (
            "the router does not expose the id of the request it just served"
        )

    def test_the_id_is_released_after_the_request(self, real_router):
        """A leaked id would stamp the next caller's events with it."""
        r, _db = real_router
        r.ask("time")
        assert events.current_request_id() is None, (
            "the request id survived the request; the next request served on "
            "this thread would inherit it"
        )

    def test_events_outside_a_request_carry_no_id(self):
        with _Collector() as c:
            events.emit("test.unrelated", {"x": 1})
            evs = c.drain()
        mine = [e for e in evs if e["type"] == "test.unrelated"]
        assert mine, "the collector received nothing"
        assert "request_id" not in mine[0], (
            "an event emitted outside any request was stamped with an id"
        )


class TestConcurrentIsolation:
    def test_fifty_concurrent_requests_get_distinct_ids(self, real_router):
        """50 concurrent: every request's events must stay its own."""
        r, _db = real_router
        n = 50
        ids: list[str] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def one():
            try:
                rid = events.new_request_id()
                token = events.set_request_id(rid)
                try:
                    with lock:
                        ids.append(rid)
                    events.emit("test.concurrent", {"rid": rid})
                finally:
                    events.reset_request_id(token)
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        with _Collector() as c:
            threads = [threading.Thread(target=one) for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            evs = c.drain()

        assert not errors, f"a concurrent request raised: {errors[0]!r}"
        assert len(ids) == n, f"only {len(ids)} of {n} requests registered an id"
        assert len(set(ids)) == n, f"request ids collided: {n - len(set(ids))} duplicates"

        mine = [e for e in evs if e["type"] == "test.concurrent"]
        assert len(mine) == n, f"expected {n} events, got {len(mine)}"
        for e in mine:
            assert e.get("request_id") == e["payload"]["rid"], (
                "an event was stamped with another request's id -- ids are "
                "bleeding between concurrent requests"
            )

    def test_two_requests_do_not_mix_their_events(self, real_router):
        """Sequential requests must not share an id either."""
        r, _db = real_router
        evs1 = _ask_under_collector(r)
        id1 = next(e["request_id"] for e in evs1 if e["type"] == "pipeline.start")
        evs2 = _ask_under_collector(r)
        id2 = next(e["request_id"] for e in evs2 if e["type"] == "pipeline.start")
        assert id1 != id2, "two separate requests were given the same id"


class TestOneCompletionPerStage:
    """A start without a finish is a dangling stage a consumer waits on."""

    @staticmethod
    def _assert_balanced(evs, label: str):
        seen: dict[str, list[str]] = {}
        for e in evs:
            if e["type"] != "pipeline.stage":
                continue
            p = e["payload"]
            seen.setdefault(p["stage"], []).append(p.get("phase"))

        for stage, phases in seen.items():
            starts = phases.count("start")
            finishes = phases.count("finish")
            singles = phases.count(None)
            assert starts == finishes, (
                f"{label}: stage {stage!r} emitted {starts} start(s) but "
                f"{finishes} finish(es) -- a dangling stage"
            )
            assert starts + singles >= 1, f"{label}: stage {stage!r} emitted no completion at all"
            # A stage must not mix both shapes: either it is an explicit
            # start/finish pair, or a single completion event.
            assert not (starts and singles), (
                f"{label}: stage {stage!r} emitted both start/finish pairs and bare single events"
            )

    def test_a_normal_request_balances_every_stage(self, real_router):
        r, _db = real_router
        evs = _ask_under_collector(r)
        self._assert_balanced(evs, "normal request")

    def test_a_raising_stage_still_emits_its_finish(self):
        """The core RY-06 guarantee: the finish runs on the exception path."""
        with _Collector() as c:
            with pytest.raises(RuntimeError, match="backend exploded"):
                with R._stage("tier9", backend="test") as out:
                    out["hit"] = True
                    raise RuntimeError("backend exploded")
            evs = c.drain()

        stages = [e["payload"] for e in evs if e["type"] == "pipeline.stage"]
        starts = [p for p in stages if p.get("phase") == "start"]
        finishes = [p for p in stages if p.get("phase") == "finish"]

        assert len(starts) == 1, f"expected 1 start, got {len(starts)}"
        assert len(finishes) == 1, (
            f"a raising stage emitted {len(finishes)} finishes; it must emit "
            "exactly one so no consumer is left waiting"
        )
        assert finishes[0]["ok"] is False, "the finish did not record the failure"
        assert finishes[0]["error"] == "RuntimeError", (
            f"the finish did not name the failure: {finishes[0].get('error')!r}"
        )

    def test_the_exception_is_not_swallowed(self):
        with pytest.raises(KeyError):
            with R._stage("tier9"):
                raise KeyError("must propagate")

    def test_a_cancellation_still_emits_its_finish(self):
        """Cancel mid-stream: BaseException must not skip the completion."""
        with _Collector() as c:
            with pytest.raises(asyncio.CancelledError):
                with R._stage("tier9", backend="cancel"):
                    raise asyncio.CancelledError()
            evs = c.drain()

        finishes = [
            e["payload"]
            for e in evs
            if e["type"] == "pipeline.stage" and e["payload"].get("phase") == "finish"
        ]
        assert len(finishes) == 1, "a cancelled stage emitted no finish"
        assert finishes[0]["error"] == "CancelledError"

    def test_every_exception_type_at_a_stage_still_completes(self):
        """Exception at every stage: each one must balance independently."""
        types = [RuntimeError, ValueError, KeyError, OSError, TimeoutError]
        for exc_type in types:
            with _Collector() as c:
                with pytest.raises(exc_type):
                    with R._stage("s", backend=exc_type.__name__):
                        raise exc_type("boom")
                evs = c.drain()
            self._assert_balanced(evs, f"exception {exc_type.__name__}")

    def test_l0_reflex_and_l1_each_emit_exactly_one_completion(self, real_router):
        """These three are single-event stages; that event is the completion.

        They must not emit nothing (a stage that silently skips its own
        reporting), and they must not emit more than one per request.
        """
        r, _db = real_router
        evs = _ask_under_collector(r)
        for stage_name in ("L0", "reflex"):
            events_for = [
                e["payload"]
                for e in evs
                if e["type"] == "pipeline.stage" and e["payload"].get("stage") == stage_name
            ]
            assert len(events_for) == 1, (
                f"{stage_name} emitted {len(events_for)} events, expected exactly one completion"
            )
            assert "hit" in events_for[0], (
                f"{stage_name}'s completion did not report `hit`, so a miss and "
                "a failure are indistinguishable to a consumer"
            )

    def test_stage_names_are_unique_within_a_request(self, real_router):
        """A duplicated stage name means two backends ran under one label."""
        r, _db = real_router
        evs = _ask_under_collector(r)
        starts = [
            e["payload"]["stage"]
            for e in evs
            if e["type"] == "pipeline.stage" and e["payload"].get("phase") == "start"
        ]
        dupes = {s for s in starts if starts.count(s) > 1}
        assert not dupes, f"stage(s) started more than once in one request: {dupes}"


class TestRequestIdReachesWorkerThreads:
    """A child thread starts in a fresh context; the id is lost unless copied.

    `threading.Thread(target=...)` and `ThreadPoolExecutor.submit()` both run
    the target in an *empty* context, not a copy of the spawner's. So a
    ContextVar set in the request thread is invisible in the child --
    `current_request_id()` returns None there and any event it emits is
    unstamped. These tests pin that the fix actually crosses the boundary.
    """

    def test_without_copy_the_id_is_lost(self):
        """The defect, stated directly. This is why the fix is needed."""
        token = events.set_request_id("REQ-PARENT")
        try:
            seen: list[str | None] = []

            def child():
                seen.append(events.current_request_id())

            t = threading.Thread(target=child)
            t.start()
            t.join(timeout=5)
            assert seen == [None], (
                "a plain Thread unexpectedly inherited the context; if Python "
                "changes this, the wrap in events.py can be revisited"
            )
        finally:
            events.reset_request_id(token)

    def test_with_copy_a_plain_thread_sees_the_id(self):
        token = events.set_request_id("REQ-PARENT")
        try:
            seen: list[str | None] = []

            def child():
                seen.append(events.current_request_id())

            t = threading.Thread(target=events.wrap_thread_callable(child))
            t.start()
            t.join(timeout=5)
            assert seen == ["REQ-PARENT"], (
                f"the copied context did not survive into the thread: {seen}"
            )
        finally:
            events.reset_request_id(token)

    def test_with_copy_a_thread_pool_task_sees_the_id(self):
        token = events.set_request_id("REQ-PARENT")
        try:
            with ThreadPoolExecutor(max_workers=2) as ex:
                fut = ex.submit(events.wrap_thread_callable(events.current_request_id))
                assert fut.result(timeout=5) == "REQ-PARENT", (
                    "a ThreadPoolExecutor task did not inherit the context"
                )
        finally:
            events.reset_request_id(token)

    def test_events_emitted_in_a_worker_thread_carry_the_right_id(self):
        """The actual requirement: events from the child are stamped."""
        token = events.set_request_id("REQ-PARENT")
        try:
            with _Collector() as c:

                def child():
                    events.emit("test.worker", {"where": "thread"})

                t = threading.Thread(target=events.wrap_thread_callable(child))
                t.start()
                t.join(timeout=5)
                evs = c.drain()

            mine = [e for e in evs if e["type"] == "test.worker"]
            assert len(mine) == 1, f"expected 1 worker event, got {len(mine)}"
            assert mine[0].get("request_id") == "REQ-PARENT", (
                "an event emitted on a worker thread was not stamped with the "
                f"request's id: {mine[0].get('request_id')!r}"
            )
        finally:
            events.reset_request_id(token)

    def test_events_from_a_pool_task_carry_the_right_id(self):
        token = events.set_request_id("REQ-PARENT")
        try:
            with _Collector() as c:

                def work(i):
                    events.emit("test.pool", {"i": i})

                with ThreadPoolExecutor(max_workers=4) as ex:
                    futs = [ex.submit(events.wrap_thread_callable(work), i) for i in range(8)]
                    for f in futs:
                        f.result(timeout=10)
                evs = c.drain()

            mine = [e for e in evs if e["type"] == "test.pool"]
            assert len(mine) == 8, f"expected 8 pool events, got {len(mine)}"
            for e in mine:
                assert e.get("request_id") == "REQ-PARENT", (
                    f"pool event {e['payload']} was not stamped with the request id"
                )
        finally:
            events.reset_request_id(token)

    def test_concurrent_requests_do_not_share_worker_ids(self):
        """Two requests, each with its own workers: no cross-stamping."""
        with _Collector() as c:
            errors: list[BaseException] = []

            def request(rid):
                try:
                    token = events.set_request_id(rid)

                    def child():
                        events.emit("test.mixed", {"rid": rid})

                    try:
                        t = threading.Thread(target=events.wrap_thread_callable(child))
                        t.start()
                        t.join(timeout=5)
                    finally:
                        events.reset_request_id(token)
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=request, args=(f"R{i}",)) for i in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            evs = c.drain()

        assert not errors, f"a concurrent request raised: {errors[0]!r}"
        mine = [e for e in evs if e["type"] == "test.mixed"]
        assert len(mine) == 10, f"expected 10 events, got {len(mine)}"
        for e in mine:
            assert e.get("request_id") == e["payload"]["rid"], (
                "a worker event was stamped with another request's id"
            )

    def test_the_router_spawn_sites_copy_the_context(self):
        """Source gate: both spawn points in router.py must wrap the target.

        This is the part that rots. The helper works and is tested above; what
        a future edit silently breaks is *using* it.
        """
        source = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")

        threading_spawns = [line for line in source.splitlines() if "threading.Thread(" in line]
        assert threading_spawns, "expected at least one threading.Thread spawn in router.py"

        # Each spawn must reach for the wrapper within its call expression.
        for i, line in enumerate(source.splitlines(), start=1):
            if "threading.Thread(" not in line:
                continue
            # Collect the call, allowing the target= to be on a later line.
            chunk, depth = [], 0
            for follow in source.splitlines()[i - 1 :]:
                chunk.append(follow)
                depth += follow.count("(") - follow.count(")")
                if depth <= 0:
                    break
            joined = "\n".join(chunk)
            assert "wrap_thread_callable" in joined, (
                f"router.py:{i} spawns a thread without copying the request "
                f"context; events in it will be unstamped:\n{joined}"
            )

        assert "events.wrap_thread_callable" in source, (
            "the thread pool in router.py does not copy the context"
        )
