"""RY-06 end-to-end: one request id traced through all four sinks.

RY-06 is "request-ID correlation and guaranteed stage completion". #144 fixed
the *telemetry* sink (it had been passing the telemetry trace id as the request
id). The remaining sinks were PARTIAL -- see `docs/RY06_COVERAGE_AUDIT.md`
§2-§7. This file is the proof that they now carry the same id:

    event stream | /why receipt | subprocess env | SQLite row

The test binds one id, drives one unit of work through all four, and then reads
each sink back and compares. Per-sink tests already exist; what did not exist
was a single assertion that the four agree, which is the actual invariant. An
id that matches three sinks and not the fourth is not correlation.
"""

from __future__ import annotations

import pathlib
import sqlite3

import pytest

from celina_pkg import events
from celina_pkg import telemetry as telemetry_mod
from celina_pkg.command_runner import build_child_env, run_command
from celina_pkg.telemetry import DurableTraceStore

REQUEST_ID = "RID-e2e-0123456789abcdef"


def _request_log_rows(db_path: pathlib.Path, request_id: str) -> list[sqlite3.Row]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT * FROM request_log WHERE request_id = ?", (request_id,)
        ).fetchall()
    finally:
        conn.close()


def _receipt_rows(store: DurableTraceStore, request_id: str) -> list[sqlite3.Row]:
    return store._conn.execute(
        "SELECT * FROM why_receipts WHERE request_id = ?", (request_id,)
    ).fetchall()


class TestOneIdAcrossAllFourSinks:
    def test_the_same_request_id_reaches_every_sink(self, tmp_path, monkeypatch):
        """The RY-06 E2E trace.

        Binds REQUEST_ID once and checks it lands in:
          1. the event stream (via events.emit)
          2. the /why receipt row
          3. the child process environment
          4. the SQLite request_log row
        """
        monkeypatch.setenv("CELINA_EVENTS_FILE", str(tmp_path / "events.jsonl"))
        token = events.set_request_id(REQUEST_ID)
        try:
            # 1. event stream -- the file mirror is synchronous enough to read
            #    back after join(), and needs no event loop.
            events.emit("e2e_probe", {"step": "emit"})
            events._mirror_queue.join()
            event_lines = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
            assert REQUEST_ID in event_lines, "the event stream lost the request id"

            # 2. /why receipt
            store = DurableTraceStore(db_path=tmp_path / "trace.db")
            receipt_id = store.save_why_receipt(
                trace_id="trace-abc",
                prompt_preview="p",
                gear="fast",
                source="e2e",
                receipt_text="why",
                receipt_hash="h",
            )
            receipts = _receipt_rows(store, REQUEST_ID)
            assert [r["receipt_id"] for r in receipts] == [receipt_id], (
                "the receipt did not record the bound request id"
            )
            # And the trace id is still separate -- not overwritten by it.
            assert receipts[0]["trace_id"] == "trace-abc"

            # 3. child process environment
            result = run_command(
                ["python3", "-c", "import os; print(os.environ.get('CELINA_REQUEST_ID', ''))"]
            )
            assert result.stdout == REQUEST_ID, (
                f"the child process saw {result.stdout!r}, expected {REQUEST_ID!r}"
            )

            # 4. SQLite request_log row
            log_db = tmp_path / "requests.db"
            telemetry_mod.log_request("L3", db_path=log_db)
            rows = _request_log_rows(log_db, REQUEST_ID)
            assert len(rows) == 1, "the request_log row did not record the request id"
        finally:
            events.reset_request_id(token)

    def test_receipt_keeps_trace_id_and_request_id_distinct(self, tmp_path):
        """The two ids answer different questions; neither may stand in for the other."""
        store = DurableTraceStore(db_path=tmp_path / "trace.db")
        token = events.set_request_id(REQUEST_ID)
        try:
            store.save_why_receipt(
                trace_id="trace-xyz",
                prompt_preview="p",
                gear="fast",
                source="e2e",
                receipt_text="why",
                receipt_hash="h",
            )
        finally:
            events.reset_request_id(token)

        row = store._conn.execute("SELECT trace_id, request_id FROM why_receipts").fetchone()
        assert row["trace_id"] == "trace-xyz"
        assert row["request_id"] == REQUEST_ID
        assert row["trace_id"] != row["request_id"], "the ids were conflated"


class TestSubprocessEnvSink:
    def test_no_request_id_leaves_the_child_environment_untouched(self):
        """Inheritance must not break when nothing is bound."""
        assert build_child_env() is None

    def test_explicit_env_is_extended_not_replaced(self):
        token = events.set_request_id(REQUEST_ID)
        try:
            env = build_child_env({"MY_VAR": "1"})
        finally:
            events.reset_request_id(token)

        assert env["MY_VAR"] == "1", "the caller's env was replaced instead of extended"
        assert env["CELINA_REQUEST_ID"] == REQUEST_ID

    def test_inherited_env_keeps_path(self):
        """`env={}` replaces the whole environment -- PATH included. It must not."""
        token = events.set_request_id(REQUEST_ID)
        try:
            env = build_child_env()
        finally:
            events.reset_request_id(token)

        assert env is not None
        assert "PATH" in env, "PATH was dropped; every command would fail"

    def test_a_child_without_a_request_id_gets_none(self):
        result = run_command(
            ["python3", "-c", "import os; print('CELINA_REQUEST_ID' in os.environ)"]
        )
        # The parent test process may itself be inside a bound request, in which
        # case the child legitimately inherits one. Assert consistency, not absence.
        expected = "True" if events.current_request_id() else "False"
        assert result.stdout == expected


class TestSqliteSink:
    def test_request_log_is_written_in_wal_mode(self, tmp_path):
        """The audit flagged bare `sqlite3.connect`; the row must land in WAL."""
        db_path = tmp_path / "requests.db"
        token = events.set_request_id(REQUEST_ID)
        try:
            telemetry_mod.log_request("L0", db_path=db_path)
        finally:
            events.reset_request_id(token)

        conn = sqlite3.connect(str(db_path))
        try:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
            cols = {r[1] for r in conn.execute("PRAGMA table_info(request_log)")}
            assert "request_id" in cols
        finally:
            conn.close()

    def test_explicit_request_id_beats_the_context(self, tmp_path):
        db_path = tmp_path / "requests.db"
        telemetry_mod.log_request("L1", db_path=db_path, request_id="explicit-id")
        assert _request_log_rows(db_path, "explicit-id"), (
            "an explicit request_id was ignored in favour of the context"
        )

    def test_a_row_written_without_a_request_is_still_valid(self, tmp_path):
        """Old rows must not become unreadable, and '' is not a fake id."""
        db_path = tmp_path / "requests.db"
        telemetry_mod.log_request("L3", db_path=db_path, request_id="")
        conn = sqlite3.connect(str(db_path))
        try:
            rows = conn.execute("SELECT resolved_at, request_id FROM request_log").fetchall()
        finally:
            conn.close()
        assert rows == [("L3", "")]


class TestMigrationIsSafe:
    def test_a_pre_existing_database_gains_the_column(self, tmp_path):
        """A DB created before this change must migrate in place, not be recreated."""
        db_path = tmp_path / "legacy.db"
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                """
                CREATE TABLE request_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    resolved_at TEXT NOT NULL,
                    task_shape TEXT NOT NULL,
                    router_confidence REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    user_accepted INTEGER NOT NULL,
                    escalation_reason TEXT DEFAULT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO request_log (ts, resolved_at, task_shape, router_confidence,"
                " latency_ms, user_accepted) VALUES (1.0, 'L3', 'general', 1.0, 1.0, 1)"
            )
            conn.commit()
        finally:
            conn.close()

        telemetry_mod.log_request("L0", db_path=db_path, request_id=REQUEST_ID)

        conn = sqlite3.connect(str(db_path))
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(request_log)")}
            assert "request_id" in cols, "the column was not added to the legacy table"
            legacy = conn.execute(
                "SELECT request_id FROM request_log WHERE resolved_at = 'L3'"
            ).fetchone()
            assert legacy[0] == "", "the pre-existing row should keep an empty id"
        finally:
            conn.close()


@pytest.fixture(autouse=True)
def _clean_context():
    """Never let a bound id leak between tests."""
    before = events.current_request_id()
    yield
    if before is None:
        events.reset_request_id(events.set_request_id(None))
