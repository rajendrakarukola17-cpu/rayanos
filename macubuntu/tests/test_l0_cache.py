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
        from celina_pkg import l0_cache

        with tempfile.TemporaryDirectory() as tmpdir:
            tel_db = Path(tmpdir) / "request_log.db"
            t0 = time.perf_counter()
            resp = l0_cache.check("2 + 3 * 4", telemetry_db_path=tel_db)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertIsNotNone(resp)
        assert resp is not None
        self.assertEqual(resp.content, "14")
        self.assertLess(elapsed_ms, 10.0, f"L0 arithmetic took {elapsed_ms:.3f}ms (>= 10ms)")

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
