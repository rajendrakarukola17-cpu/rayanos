import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from celina_pkg import telemetry


def insert(path, tier, confidence=1.0, days_ago=0, accepted=True, latency=10):
    telemetry.log_request(
        tier, router_confidence=confidence, user_accepted=accepted, latency_ms=latency, db_path=path
    )
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE request_log SET ts=? WHERE id=(SELECT MAX(id) FROM request_log)",
            ((datetime.now(UTC) - timedelta(days=days_ago)).timestamp(),),
        )


def test_empty_db_returns_zero_series(tmp_path):
    path = tmp_path / "missing.db"
    trend = telemetry.get_trend(days=7, db_path=path)
    assert len(trend["dates"]) == 7 and trend["local_resolution_rate"] == [0.0] * 7
    assert trend["router_confidence_histogram"] == {} and not path.exists()


def test_trend_sees_logged_rows(tmp_path):
    path = tmp_path / "db"
    insert(path, "L3")
    insert(path, "L4")
    trend = telemetry.get_trend(days=7, db_path=path)
    assert trend["local_resolution_rate"][-1] == 0.5
    assert trend["local_quality"][-1] == 1
    assert trend["avg_latency_by_tier"] == {"L3": 10, "L4": 10}


def test_trend_reads_legacy_database_without_changing_it(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE request_log (ts REAL, resolved_at TEXT, router_confidence REAL, "
            "latency_ms REAL, user_accepted INTEGER)"
        )
        conn.execute(
            "INSERT INTO request_log VALUES (?, 'L4', 0.5, 10, 1)",
            (datetime.now(UTC).timestamp(),),
        )

    original = path.read_bytes()
    trend = telemetry.get_trend(days=2, db_path=path)
    assert trend["avg_latency_by_tier"] == {"L4": 10}
    assert trend["escalation_reasons"] == {}
    assert path.read_bytes() == original


def test_trend_handles_gaps(tmp_path):
    path = tmp_path / "db"
    insert(path, "L3", days_ago=0)
    insert(path, "L4", days_ago=4)
    trend = telemetry.get_trend(days=30, db_path=path)
    assert len(trend["dates"]) == 30
    assert trend["local_resolution_rate"][-4:-1] == [0.0] * 3


def test_trend_histogram_buckets(tmp_path):
    path = tmp_path / "db"
    for confidence in (0.05, 0.15, 0.55):
        insert(path, "L1", confidence=confidence)
    assert telemetry.get_trend(db_path=path)["router_confidence_histogram"] == {
        0.0: 1,
        0.1: 1,
        0.5: 1,
    }


def test_invalid_days(tmp_path):
    with pytest.raises(ValueError):
        telemetry.get_trend(0, db_path=tmp_path / "db")
