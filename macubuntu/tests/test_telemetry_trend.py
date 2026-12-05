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


class TestTrendSqlIsNotInterpolated:
    """The `-ll` bandit gate must stay clean, and both schema branches must run.

    `get_trend` used to build its statement by interpolating a column name
    (`f"... {reason_expr} FROM request_log ..."`), which bandit reports as B608
    (hardcoded_sql_expressions, Medium) and which failed both the `ci.yml` and
    `celina-ci.yml` bandit gates, plus `test_bandit_ll_is_clean`. The identifier
    was never attacker-controlled, but a query assembled by interpolation is
    indistinguishable from an injectable one, so the fix removes the pattern.

    Source-level assertion on purpose: the defect is the *shape* of the statement,
    not any runtime value, so a behavioural test alone cannot catch a regression.
    """

    def _source(self) -> str:
        import inspect

        return inspect.getsource(telemetry.get_trend)

    def test_no_interpolated_select_statement(self) -> None:
        """No f-string inside `get_trend` may contain a SELECT.

        Deliberately an `ast` walk, not a line-prefix match. A first attempt
        keyed on lines *starting* with `f"` and a mutation slipped through:
        `sql = (f"SELECT ts, {col} ...")` starts with `sql`, not `f"`. Walking
        JoinedStr nodes catches the interpolation wherever it sits — including
        split across implicit concatenation — and cannot be dodged by
        reindenting or reassigning first.
        """
        import ast
        import textwrap

        tree = ast.parse(textwrap.dedent(self._source()))
        offenders: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr):
                continue
            literal = "".join(
                v.value
                for v in node.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            )
            if "SELECT" in literal.upper():
                offenders.append(
                    ast.get_source_segment(textwrap.dedent(self._source()), node) or literal
                )
        assert offenders == [], (
            f"get_trend interpolates a SQL statement again (bandit B608): {offenders}"
        )

    def test_escalation_reason_branch_and_fallback_both_execute(self, tmp_path) -> None:
        """One branch per schema; both must return rows, not silently skip."""
        from datetime import UTC, datetime

        # Branch 1: schema WITH escalation_reason.
        with_reason = tmp_path / "with.db"
        insert(with_reason, "L4", confidence=0.2, accepted=False, latency=100)
        got = telemetry.get_trend(days=7, db_path=with_reason)
        assert got["local_resolution_rate"][-1] == 0.0, "L4 row should not count as local"
        assert got["avg_latency_by_tier"] == {"L4": 100}, got["avg_latency_by_tier"]

        # Branch 2: same data, column absent -> the literal NULL fallback runs.
        without = tmp_path / "without.db"
        insert(without, "L3", confidence=0.9, accepted=True, latency=10)
        import sqlite3

        with sqlite3.connect(without) as conn:
            conn.execute("ALTER TABLE request_log DROP COLUMN escalation_reason")
        got2 = telemetry.get_trend(days=7, db_path=without)
        assert got2["local_resolution_rate"][-1] == 1.0, "L3 row should count as local"
        assert got2["avg_latency_by_tier"] == {"L3": 10}, got2["avg_latency_by_tier"]
        assert got2["escalation_reasons"] == {}
        _ = datetime, UTC  # imported above for the shared helper's contract
