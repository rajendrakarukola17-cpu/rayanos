"""Acceptance tests for celina_pkg.telemetry (request_log + weekly_rollup)."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


class TestTelemetryAcceptance(unittest.TestCase):
    def test_one_request_writes_one_row_and_weekly_rollup_returns_float(self) -> None:
        from celina_pkg import telemetry

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "request_log.db"
            telemetry.log_request(
                resolved_at="L0",
                task_shape="math",
                router_confidence=1.0,
                latency_ms=0.42,
                user_accepted=True,
                db_path=db_path,
            )

            conn = sqlite3.connect(str(db_path))
            try:
                count = conn.execute("SELECT COUNT(*) FROM request_log").fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(count, 1)

            rollup = telemetry.weekly_rollup(db_path=db_path)
            self.assertIsInstance(rollup["local_resolution_rate"], float)
            self.assertIsInstance(rollup["local_quality"], float)
            self.assertEqual(rollup["local_resolution_rate"], 1.0)
            self.assertEqual(rollup["local_quality"], 1.0)


if __name__ == "__main__":
    unittest.main()
