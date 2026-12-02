"""Agent 2 / Gear 0: L1 semantic cache (same SQLite DB as Agent 1's L0)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0, l0_cache  # noqa: E402


def test_l1_cache_uses_same_db_as_l0(tmp_path):
    assert gear0._l1_db_path(tmp_path / "x.db") == tmp_path / "x.db"
    # Default path equality: L1 lives in the very file L0 writes to.
    assert gear0._l1_db_path() == l0_cache._default_l0_db()


def test_paraphrase_hits_l1_within_threshold(tmp_path):
    db = tmp_path / "l0_exact.db"
    gear0.cache_store("how do I reset my password", "Use Settings > Security > Reset.", db_path=db)
    hit = gear0.cache_lookup("how can I reset my password", db_path=db)
    assert hit is not None
    assert hit.content == "Use Settings > Security > Reset."
    assert hit.source == "L1:semantic"


def test_unrelated_misses_l1(tmp_path):
    db = tmp_path / "l0_exact.db"
    gear0.cache_store("how do I reset my password", "Use Settings > Security > Reset.", db_path=db)
    miss = gear0.cache_lookup("what is the capital of France", db_path=db)
    assert miss is None
