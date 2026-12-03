"""Tests for Fix 3: unified telemetry logging to SQLite request_log."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_CELINA_DIR = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import router, telemetry  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    return tmp_path


def _read_resolved_at(tmp_path: Path) -> list[str]:
    db_path = tmp_path / "celina" / "telemetry" / "request_log.db"
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    try:
        return [r[0] for r in conn.execute("SELECT resolved_at FROM request_log").fetchall()]
    finally:
        conn.close()


def test_l0_hit_written_to_sqlite(tmp_path: Path) -> None:
    cr = router.CelinaRouter()
    reply, src = cr.ask("2+2", mode="local", dry_run=True)
    assert reply == "4"
    assert src.startswith("L0")
    assert "L0" in _read_resolved_at(tmp_path)


def test_l1_hit_written_to_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cr = router.CelinaRouter()
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(
        router._gear0,
        "cache_lookup",
        lambda _q: SimpleNamespace(content="cached L1 answer", latency_ms=1.5),
    )

    reply, src = cr.ask("unique semantic query xyz", mode="local", dry_run=True)
    assert reply == "cached L1 answer"
    assert src == "gear0_l1_cache"
    assert "L1" in _read_resolved_at(tmp_path)


def test_tier05_hit_written_to_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cr = router.CelinaRouter()
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(router._gear0, "cache_lookup", lambda _q: None)
    monkeypatch.setattr(
        cr, "_tier0_5_micro_classify", lambda *a, **kw: ("micro answer", None, "tier0_5_micro")
    )

    reply, src = cr.ask("unique micro query xyz", mode="local", dry_run=True)
    assert reply == "micro answer"
    assert "L3" in _read_resolved_at(tmp_path)


def test_escalation_written_to_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cr = router.CelinaRouter()
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(router._gear0, "cache_lookup", lambda _q: None)
    monkeypatch.setattr(cr, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(cr, "_tier1_available", lambda: True)
    monkeypatch.setattr(
        cr, "_maybe_preempt_main_brain", lambda *a, **kw: ("escalated answer", "main_brain")
    )

    reply, src = cr.ask("complex multi-step reasoning query", mode="auto", dry_run=True)
    assert reply == "escalated answer"
    assert src == "main_brain"
    assert "L4" in _read_resolved_at(tmp_path)


def test_weekly_rollup_reflects_mixed_traffic() -> None:
    # 6 L3 hits + 4 L4 hits + 2 L0 hits => 8 local / 12 total = 0.6667
    for _ in range(6):
        telemetry.log_request(
            resolved_at="L3",
            task_shape="short_gen",
            router_confidence=0.9,
            latency_ms=100,
            user_accepted=True,
        )
    for _ in range(4):
        telemetry.log_request(
            resolved_at="L4",
            task_shape="multi_step",
            router_confidence=0.5,
            latency_ms=2000,
            user_accepted=True,
        )
    for _ in range(2):
        telemetry.log_request(
            resolved_at="L0",
            task_shape="math",
            router_confidence=1.0,
            latency_ms=1,
            user_accepted=True,
        )

    rollup = telemetry.weekly_rollup()
    assert rollup["local_resolution_rate"] == pytest.approx(8 / 12)
    assert rollup["local_quality"] == pytest.approx(1.0)
