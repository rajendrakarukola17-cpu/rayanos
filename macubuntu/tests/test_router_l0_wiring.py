"""Tests for Fix 1: l0_cache.check() wired into CelinaRouter.ask()."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_CELINA_DIR = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import l0_cache, router, telemetry  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return tmp_path


def test_l0_fires_on_math() -> None:
    cr = router.CelinaRouter()
    reply, src = cr.ask("2+2", mode="local", dry_run=True)
    assert reply == "4"
    assert src.startswith("L0")


def test_l0_fires_on_exact_cache(tmp_path: Path) -> None:
    # The exact tier is scoped to a conversation, so the row has to be written
    # under the id the router will look it up with -- a brand-new router starts
    # in a fresh conversation. Writing it unscoped here used to work only
    # because the tier was global; that is the defect this scoping removes.
    cr = router.CelinaRouter()
    l0_cache.store_exact(
        "what is the capital of france", "Paris", conversation_id=cr.conversation_id
    )
    reply, src = cr.ask("what is the capital of france", mode="local", dry_run=True)
    assert reply == "Paris"
    assert src == "L0:exact"


def test_l0_exact_is_scoped_per_conversation(tmp_path: Path) -> None:
    """Same prompt in two conversations must not share one cached answer."""
    cr_a = router.CelinaRouter()
    cr_b = router.CelinaRouter()
    cr_b.conversation_id = "conv-B"
    l0_cache.store_exact("what is my bank balance", "100", conversation_id=cr_a.conversation_id)
    l0_cache.store_exact("what is my bank balance", "999", conversation_id="conv-B")
    reply_a, src_a = cr_a.ask("what is my bank balance", mode="local", dry_run=True)
    reply_b, src_b = cr_b.ask("what is my bank balance", mode="local", dry_run=True)
    assert (reply_a, src_a) == ("100", "L0:exact")
    assert (reply_b, src_b) == ("999", "L0:exact"), "conv-B got conv-A's cached answer"


def test_l0_fires_on_regex(monkeypatch: pytest.MonkeyPatch) -> None:
    cr = router.CelinaRouter()
    tier1_spy = MagicMock(side_effect=AssertionError("Model tier should not be called on L0 hit"))
    monkeypatch.setattr(cr, "_tier1_local_fast", tier1_spy)
    reply, src = cr.ask("hello", mode="local", dry_run=True)
    assert "Hello" in reply
    assert src == "L0:pattern"
    tier1_spy.assert_not_called()


def test_l0_miss_falls_through(monkeypatch: pytest.MonkeyPatch) -> None:
    cr = router.CelinaRouter()
    l1_called = []

    def _fake_l1(q: str):
        l1_called.append(q)
        return None

    monkeypatch.setattr(router._gear0, "cache_lookup", _fake_l1)
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(cr, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(cr, "_tier1_available", lambda: True)
    monkeypatch.setattr(cr, "_maybe_preempt_main_brain", lambda *a, **kw: (None, None))
    monkeypatch.setattr(
        cr, "_tier1_local_fast", lambda *a, **kw: ("Quantum mechanics reply", None, "tier1")
    )

    reply, src = cr.ask("explain quantum mechanics", mode="local", dry_run=True)
    assert reply == "Quantum mechanics reply"
    assert l1_called == ["explain quantum mechanics"]


def test_l0_telemetry_row_written(tmp_path: Path) -> None:
    cr = router.CelinaRouter()
    reply, src = cr.ask("2+2", mode="local", dry_run=True)
    assert reply == "4"
    assert src.startswith("L0")

    rollup = telemetry.weekly_rollup()
    assert rollup["local_resolution_rate"] == pytest.approx(1.0)

    db_path = tmp_path / "celina" / "telemetry" / "request_log.db"
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT resolved_at FROM request_log").fetchall()
    finally:
        conn.close()
    assert any(r[0] == "L0" for r in rows)
