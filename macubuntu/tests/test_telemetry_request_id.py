"""The telemetry request id must be the RY-06 id, not the W3C trace id.

`router.py` used to build the id it passed as `request_id=` from
`trace.trace_id` -- the **telemetry** id, a 32-hex W3C trace minted by
`telemetry.new_trace_id()`. That value has nothing to do with
`events.new_request_id()`, so every telemetry row was labelled with an id that
could never match the event stream for the same request. Joining telemetry back
to events was a timestamp guess.

Two identifiers exist and both are wanted, for different purposes:

  request_id          RY-06, from the event stream -- the join key
  telemetry_trace_id  W3C 32-hex, from telemetry.py -- the span tree key

They must stay distinct, correctly named, and the request id must match the
events.
"""

from __future__ import annotations

import sys
from pathlib import Path
import re

import pytest

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import events  # noqa: E402
from celina_pkg import router as R  # noqa: E402

W3C_TRACE = "a" * 32  # 32-hex, the shape telemetry.new_trace_id() returns


class _CapturingTelemetry:
    """Stands in for the JSONL request-telemetry sink."""

    def __init__(self):
        self.records: list[dict] = []

    def log_request(self, **kwargs):
        self.records.append(kwargs)
        return kwargs


@pytest.fixture()
def sink(monkeypatch):
    cap = _CapturingTelemetry()
    monkeypatch.setattr(R, "get_request_telemetry", lambda: cap)
    return cap


class TestRequestIdIsTheEventId:
    def test_the_router_derives_req_id_from_the_event_stream(self, sink, monkeypatch, tmp_path):
        """Not `_log_resolved` in isolation -- the derivation in `_post_ollama`.

        This is the assertion that actually fails when the router goes back to
        building `req_id` out of `trace.trace_id`: the id is never passed in by
        the test, only bound in the context.
        """
        from celina_pkg import l0_cache
        from celina_pkg import memory

        db = memory.MemoryDB(str(tmp_path / "m.db"))
        r = R.CelinaRouter(db=db)
        r.cache = _NoCache()
        cache = l0_cache.get_l0_cache()
        monkeypatch.setattr(cache, "make_key", lambda **_k: "k")
        monkeypatch.setattr(
            cache, "lookup", lambda _k: {"choices": [{"message": {"content": "cached"}}]}
        )

        rid = events.new_request_id()
        token = events.set_request_id(rid)
        try:
            r._post_ollama([{"role": "user", "content": "x"}], gear="fast", use_tools=False)
        finally:
            events.reset_request_id(token)

        assert len(sink.records) == 1, f"expected one telemetry row, got {len(sink.records)}"
        assert sink.records[0]["request_id"] == rid, (
            "the router did not derive its telemetry request_id from the event "
            f"stream: {sink.records[0]['request_id']!r} != {rid!r}"
        )

    def test_the_two_ids_are_different_values(self, sink):
        rid = events.new_request_id()
        token = events.set_request_id(rid)
        try:
            R._log_resolved(
                resolved_at="L0",
                request_id=events.current_request_id(),
                telemetry_trace_id=W3C_TRACE,
                backend="test",
                model="m",
                gear="fast",
                cache_hit=True,
                status="ok",
            )
        finally:
            events.reset_request_id(token)

        rec = sink.records[0]
        telemetry_id = (rec.get("extra") or {}).get("telemetry_trace_id")
        assert telemetry_id == W3C_TRACE, (
            f"the telemetry trace id was not preserved separately: {rec.get('extra')!r}"
        )
        assert rec["request_id"] != telemetry_id, (
            "request_id and telemetry_trace_id collapsed to the same value; they "
            "are different identifier spaces and must not be conflated"
        )

    def test_the_fields_are_named_distinctly(self, sink):
        """Guards a rename that would re-introduce the ambiguity."""
        rid = events.new_request_id()
        token = events.set_request_id(rid)
        try:
            R._log_resolved(
                resolved_at="L0",
                request_id=events.current_request_id(),
                telemetry_trace_id=W3C_TRACE,
                backend="test",
                model="m",
                gear="fast",
                cache_hit=True,
                status="ok",
            )
        finally:
            events.reset_request_id(token)

        rec = sink.records[0]
        assert "request_id" in rec, "the telemetry row does not name request_id"
        extra = rec.get("extra") or {}
        assert "telemetry_trace_id" in extra, (
            "the W3C trace is not carried under its own name; it must not be folded into request_id"
        )
        # Neither id may masquerade under the other's name.
        assert extra["telemetry_trace_id"] != rec["request_id"]

    def test_an_unknown_extra_key_does_not_lose_the_row(self, sink):
        """The failure mode that made this silent: TypeError, swallowed.

        `log_request` has a fixed signature. A key it does not name used to
        raise TypeError inside a `try/except` that only logged a warning, so the
        row disappeared and nothing failed.
        """
        rid = events.new_request_id()
        token = events.set_request_id(rid)
        try:
            R._log_resolved(
                resolved_at="L0",
                request_id=events.current_request_id(),
                telemetry_trace_id=W3C_TRACE,
                backend="test",
                model="m",
                gear="fast",
                cache_hit=True,
                status="ok",
                some_future_key="value",
            )
        finally:
            events.reset_request_id(token)

        assert len(sink.records) == 1, (
            "the telemetry row was dropped because an unknown key raised "
            "TypeError; the spill must go into `extra` instead"
        )
        extra = sink.records[0].get("extra") or {}
        assert extra.get("some_future_key") == "value", f"the spilled key was lost: {extra!r}"
        assert extra.get("telemetry_trace_id") == W3C_TRACE


class TestAgainstTheEventStream:
    def test_request_id_matches_the_events_of_the_same_request(self, sink, monkeypatch, tmp_path):
        """The join this whole change exists for, asserted end to end.

        A request id is bound, a real `_post_ollama` runs, and the telemetry row
        it writes must carry that id -- the same id any event emitted during the
        request would carry. A consumer holding the telemetry row can therefore
        find the events, which is exactly what was impossible when the row was
        labelled with the W3C trace id.
        """
        from celina_pkg import memory

        db = memory.MemoryDB(str(tmp_path / "m.db"))
        r = R.CelinaRouter(db=db)
        r.cache = _NoCache()

        # Force the L0 completion-cache hit: that is the branch that calls
        # _log_resolved before any model is reached, so no backend is needed.
        from celina_pkg import l0_cache

        cache = l0_cache.get_l0_cache()
        monkeypatch.setattr(cache, "make_key", lambda **_k: "k")
        monkeypatch.setattr(
            cache, "lookup", lambda _k: {"choices": [{"message": {"content": "cached"}}]}
        )

        rid = events.new_request_id()
        token = events.set_request_id(rid)
        try:
            # What an event emitted right now would carry -- the id a consumer
            # sees on the stream. Read it from the same ContextVar events.emit
            # reads, so this asserts the value the stream would be stamped with.
            stream_ids = [events.current_request_id()] if events.current_request_id() else []
            assert stream_ids == [rid], (
                f"the event layer is not holding the bound request id: {stream_ids}"
            )

            r._post_ollama([{"role": "user", "content": "x"}], gear="fast", use_tools=False)
        finally:
            events.reset_request_id(token)

        assert sink.records, "the request wrote no telemetry row"
        telemetry_ids = {rec.get("request_id") for rec in sink.records}
        assert telemetry_ids == {rid}, (
            "the telemetry row's request_id is not the id the event stream "
            f"carried for the same request: telemetry={telemetry_ids} stream={set(stream_ids)}"
        )


class _NoCache:
    def get(self, *_a, **_k):
        return None

    def put(self, *_a, **_k):
        return None

    @staticmethod
    def clear():
        return None


class TestNoConflationInSource:
    """Source gate: the specific bug must not be reintroduced."""

    def test_req_id_is_not_built_from_trace_id(self):
        src = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        bad = re.findall(r'req_id\s*=\s*getattr\(\s*trace\s*,\s*["\']trace_id["\']', src)
        assert not bad, (
            "router.py builds req_id from trace.trace_id again -- that is the "
            "telemetry id and it will not match the event stream"
        )

    def test_req_id_prefers_the_event_request_id(self):
        src = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        assert "events.current_request_id()" in src, (
            "router.py no longer reads the RY-06 request id from the event layer"
        )
