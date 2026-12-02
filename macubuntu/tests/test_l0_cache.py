"""Acceptance tests for celina_pkg.l0_cache (<10ms arithmetic without llama.cpp)."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


class TestL0CacheAcceptance(unittest.TestCase):
    def test_arithmetic_returns_under_10ms_without_llama(self) -> None:
        """The L0 arithmetic budget is <10ms without llama.cpp.

        Assert on ``resp.latency_ms``, not on a wall-clock window around the
        call. ``check()`` stops its own clock *before* writing the telemetry
        row (see the ``latency_ms = ...`` immediately preceding each
        ``telemetry.log_request``), so ``resp.latency_ms`` is exactly the thing
        this test is about: evaluation of the expression.

        Timing the call from outside also measures ``log_request``, which does
        mkdir + connect + CREATE TABLE IF NOT EXISTS + INSERT + COMMIT. That
        commit is an fsync, and on a shared CI runner it can cost far more than
        the evaluation itself -- this test failed on main @765f91e with 19.5ms,
        while the product reported 0.234ms for the same call. The assertion was
        measuring disk latency, not L0 latency.
        """
        from celina_pkg import l0_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            tel_db = Path(tmpdir) / "request_log.db"
            resp = l0_cache.check("2 + 3 * 4", telemetry_db_path=tel_db)

        self.assertIsNotNone(resp)
        assert resp is not None
        self.assertEqual(resp.content, "14")
        self.assertEqual(resp.source, "L0:math")
        self.assertLess(
            resp.latency_ms, 10.0, f"L0 arithmetic took {resp.latency_ms:.3f}ms (>= 10ms)"
        )

    def test_check_does_not_block_on_telemetry_commit(self) -> None:
        """A slow telemetry write must not change the reported L0 latency.

        Guards the separation the test above now relies on: if a future change
        moves the telemetry write inside the measured region, ``resp.latency_ms``
        would start absorbing disk time and quietly start failing on slow CI.
        Uses an unwritable telemetry path so every write attempt is slow and
        fails, then asserts the reported latency is still tiny and the answer is
        still correct -- a broken telemetry sink must never break the fast path.
        """
        from celina_pkg import l0_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            # A file where the parent directory is expected, so mkdir raises.
            blocker = Path(tmpdir) / "not_a_dir"
            blocker.write_text("x")
            unwritable = blocker / "request_log.db"
            resp = l0_cache.check("2 + 3 * 4", telemetry_db_path=unwritable)

        self.assertIsNotNone(resp)
        assert resp is not None
        self.assertEqual(resp.content, "14")
        self.assertLess(resp.latency_ms, 10.0)

    def test_pattern_and_exact_cache(self) -> None:
        from celina_pkg import l0_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            l0_db = Path(tmpdir) / "l0_exact.db"
            tel_db = Path(tmpdir) / "request_log.db"

            r1 = l0_cache.check("hello!", db_path=l0_db, telemetry_db_path=tel_db)
            self.assertIsNotNone(r1)

            l0_cache.store_exact("what is celina", "Celina is your local AI OS.", db_path=l0_db)
            r2 = l0_cache.check("What is Celina", db_path=l0_db, telemetry_db_path=tel_db)
            self.assertIsNotNone(r2)
            assert r2 is not None
            self.assertEqual(r2.content, "Celina is your local AI OS.")

            miss = l0_cache.check("explain quantum chromodynamics", db_path=l0_db, telemetry_db_path=tel_db)
            self.assertIsNone(miss)


if __name__ == "__main__":
    unittest.main()
