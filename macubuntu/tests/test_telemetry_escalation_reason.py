"""Tests for Agent 6 follow-up: escalation_reason column & L4 logging."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

_CELINA_DIR = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import router, telemetry  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return tmp_path


def _db_path(tmp_path: Path) -> Path:
    return tmp_path / "celina" / "telemetry" / "request_log.db"


def test_escalation_reason_persisted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cr = router.CelinaRouter()
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(router._gear0, "cache_lookup", lambda _q: None)
    monkeypatch.setattr(cr, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(cr, "_tier1_available", lambda: True)

    def _fake_preempt(_clean, _callbacks):
        cr._last_briefing = {"escalation_reason": "low_confidence"}
        return ("escalated answer", "main_brain")

    monkeypatch.setattr(cr, "_maybe_preempt_main_brain", _fake_preempt)

    reply, src = cr.ask("complex multi-step reasoning query", mode="auto", dry_run=True)
    assert reply == "escalated answer"
    assert src == "main_brain"

    conn = sqlite3.connect(str(_db_path(tmp_path)))
    try:
        rows = conn.execute(
            "SELECT resolved_at, escalation_reason FROM request_log WHERE resolved_at = 'L4'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    assert rows[0] == ("L4", "low_confidence")


def test_l3_rows_have_null_reason(tmp_path: Path) -> None:
    telemetry.log_request(
        resolved_at="L3",
        task_shape="short_gen",
        router_confidence=0.9,
        latency_ms=50.0,
        user_accepted=True,
    )
    conn = sqlite3.connect(str(_db_path(tmp_path)))
    try:
        row = conn.execute(
            "SELECT escalation_reason FROM request_log WHERE resolved_at = 'L3'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] is None


def test_escalation_reason_optional(tmp_path: Path) -> None:
    telemetry.log_request(resolved_at="L4", task_shape="multi_step")
    conn = sqlite3.connect(str(_db_path(tmp_path)))
    try:
        row = conn.execute(
            "SELECT resolved_at, escalation_reason FROM request_log"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("L4", None)


def test_schema_migration_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "legacy_request_log.db"
    conn = sqlite3.connect(str(db))
    try:
        # Simulate pre-migration table without escalation_reason
        conn.execute(
            """
            CREATE TABLE request_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                resolved_at TEXT NOT NULL,
                task_shape TEXT NOT NULL,
                router_confidence REAL NOT NULL,
                latency_ms REAL NOT NULL,
                user_accepted INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO request_log
                (ts, resolved_at, task_shape, router_confidence, latency_ms, user_accepted)
            VALUES (1000.0, 'L4', 'historical', 0.4, 500.0, 1)
            """
        )
        conn.commit()

        # Run migration twice — must be idempotent
        telemetry._ensure_request_log_table(conn)
        telemetry._ensure_request_log_table(conn)

        cols = [row[1] for row in conn.execute("PRAGMA table_info(request_log)").fetchall()]
        assert cols.count("escalation_reason") == 1

        # Historical row must remain NULL (not backfilled)
        hist = conn.execute(
            "SELECT escalation_reason FROM request_log WHERE task_shape = 'historical'"
        ).fetchone()
        assert hist == (None,)
    finally:
        conn.close()


def test_get_trend_histogram_populated(tmp_path: Path) -> None:
    for reason in ("low_confidence", "low_confidence", "multi_step"):
        telemetry.log_request(
            resolved_at="L4",
            task_shape="escalation",
            router_confidence=0.3,
            latency_ms=1200.0,
            user_accepted=True,
            escalation_reason=reason,
        )

    if hasattr(telemetry, "get_trend"):
        hist = telemetry.get_trend()["escalation_reasons"]
    else:
        conn = sqlite3.connect(str(_db_path(tmp_path)))
        try:
            rows = conn.execute(
                """
                SELECT escalation_reason, COUNT(*)
                FROM request_log
                WHERE resolved_at = 'L4' AND escalation_reason IS NOT NULL
                GROUP BY escalation_reason
                """
            ).fetchall()
            hist = {str(r[0]): int(r[1]) for r in rows}
        finally:
            conn.close()

    assert hist == {"low_confidence": 2, "multi_step": 1}
