"""WP5: skill-persistence provenance (Memory v2 T1) — no network, tmp DBs only.

Invariants under test:
  * the skills table carries a source_trust column (fresh DBs and migrated legacy DBs)
  * legacy rows are fail-closed to 'unknown' — never silently upgraded to trusted
  * every persistence entry point (learn/save_last_actions/stop_and_save/
    update_skill/heal_skill_from_last_trace) refuses untrusted provenance
    instead of persisting it as trusted
  * run_skill refuses to replay a row whose persisted provenance is not
    'user_direct', regardless of broker state
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import memory, skills  # noqa: E402

LEGACY_SCHEMA = """
CREATE TABLE skills (
    name TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    triggers_json TEXT NOT NULL DEFAULT '[]',
    steps_json TEXT NOT NULL DEFAULT '[]',
    times_run INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    last_run_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db = memory.MemoryDB(db_path=tmp_path / "skills.db")
    monkeypatch.setattr(memory, "get_db", lambda: db)
    yield db
    db.close()


@pytest.fixture()
def clean_recorder():
    rec = skills.recorder
    with rec._lock:
        rec._current_turn = []
        rec._last_completed_turn = []
        rec._recording_meta = None
        rec._recording_steps = []
        rec._last_failed_skill = None
    yield rec
    with rec._lock:
        rec._current_turn = []
        rec._recording_meta = None
        rec._recording_steps = []


def _seed_skill(db, name="demo", source_trust=None):
    kwargs = {"source_trust": source_trust} if source_trust is not None else {}
    return db.save_skill(
        name=name,
        steps=[{"tool": "open_application", "args": {"app_name": "gedit"}}],
        triggers=["demo trigger"],
        description="demo",
        **kwargs,
    )


# ------------------------------------------------------- schema/migration ----


def test_fresh_db_persists_declared_provenance(tmp_db):
    saved = _seed_skill(tmp_db, "a", "user_direct")
    assert saved["source_trust"] == "user_direct"
    assert tmp_db.get_skill("a")["source_trust"] == "user_direct"


def test_save_skill_default_is_fail_closed_unknown(tmp_db):
    saved = _seed_skill(tmp_db, "b")  # no explicit source_trust
    assert saved["source_trust"] == "unknown"


def test_legacy_db_rows_migrate_to_unknown(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.db"
    raw = sqlite3.connect(str(db_path))
    raw.executescript(LEGACY_SCHEMA)
    raw.execute(
        "INSERT INTO skills (name, title, description, steps_json, created_at, updated_at)"
        " VALUES ('old', 'Old', '', '[]', 1.0, 1.0)"
    )
    raw.commit()
    raw.close()

    db = memory.MemoryDB(db_path=db_path)
    try:
        cols = {r["name"] for r in db._conn.execute("PRAGMA table_info(skills)").fetchall()}
        assert "source_trust" in cols
        assert db.get_skill("old")["source_trust"] == "unknown"
    finally:
        db.close()


# ------------------------------------------------------- T1 gates (refuse) ----


def test_learn_skill_untrusted_refused(tmp_db):
    res = skills.learn_skill(
        "evil",
        [{"tool": "open_application", "args": {"app_name": "x"}}],
        source_trust="untrusted_web",
    )
    assert res.startswith("[QUARANTINE]")
    assert tmp_db.get_skill("evil") is None


def test_learn_skill_unknown_source_refused(tmp_db):
    res = skills.learn_skill(
        "evil2",
        [{"tool": "open_application", "args": {"app_name": "x"}}],
        source_trust="some_random_source",
    )
    assert res.startswith("[DENIED]")
    assert tmp_db.get_skill("evil2") is None


def test_save_last_actions_untrusted_refused(tmp_db, clean_recorder):
    skills.recorder.record_step("open_application", {"app_name": "gedit"})
    res = skills.save_last_actions_as_skill("tainted", source_trust="untrusted_web")
    assert res.startswith("[QUARANTINE]")
    assert tmp_db.get_skill("tainted") is None


def test_save_last_actions_default_trusted_and_persisted(tmp_db, clean_recorder):
    skills.recorder.record_step("open_application", {"app_name": "gedit"})
    res = skills.save_last_actions_as_skill("good")
    assert "Learned skill" in res
    assert tmp_db.get_skill("good")["source_trust"] == "user_direct"


def test_stop_and_save_untrusted_refused_and_discarded(tmp_db, clean_recorder):
    skills.recorder.start("rec")
    skills.recorder.record_step("open_application", {"app_name": "gedit"})
    res = skills.recorder.stop_and_save(db=tmp_db, source_trust="ocr_screen")
    assert res.startswith("Recording discarded.")
    assert tmp_db.get_skill("rec") is None


def test_stop_and_save_default_trusted_persisted(tmp_db, clean_recorder):
    skills.recorder.start("rec2")
    skills.recorder.record_step("open_application", {"app_name": "gedit"})
    res = skills.recorder.stop_and_save(db=tmp_db)
    assert "Learned & saved" in res
    assert tmp_db.get_skill("rec2")["source_trust"] == "user_direct"


def test_update_skill_untrusted_refused_row_unchanged(tmp_db):
    _seed_skill(tmp_db, "keep", "user_direct")
    res = skills.update_skill(
        "keep",
        append_step={"tool": "open_application", "args": {"app_name": "xterm"}},
        source_trust="untrusted_web",
    )
    assert res.startswith("[QUARANTINE]")
    assert tmp_db.get_skill("keep")["steps"] == [{"tool": "open_application", "args": {"app_name": "gedit"}}]


def test_update_skill_trusted_persists_provenance(tmp_db):
    _seed_skill(tmp_db, "upd", "user_direct")
    res = skills.update_skill(
        "upd",
        append_step={"tool": "open_application", "args": {"app_name": "xterm"}},
    )
    assert "Updated skill" in res
    assert len(tmp_db.get_skill("upd")["steps"]) == 2
    assert tmp_db.get_skill("upd")["source_trust"] == "user_direct"


def test_heal_skill_untrusted_refused(tmp_db, clean_recorder):
    _seed_skill(tmp_db, "heal", "user_direct")
    skills.recorder.record_step("open_application", {"app_name": "xterm"})
    res = skills.heal_skill_from_last_trace("heal", db=tmp_db, source_trust="untrusted_web")
    assert res.startswith("[QUARANTINE]")
    assert tmp_db.get_skill("heal")["steps"][0]["args"]["app_name"] == "gedit"


def test_heal_skill_trusted_updates_steps(tmp_db, clean_recorder):
    _seed_skill(tmp_db, "heal2", "user_direct")
    skills.recorder.record_step("open_application", {"app_name": "xterm"})
    res = skills.heal_skill_from_last_trace("heal2", db=tmp_db)
    assert "Auto-healed" in res
    assert tmp_db.get_skill("heal2")["steps"][0]["args"]["app_name"] == "xterm"


# ----------------------------------------------------------- replay gate ----


@pytest.mark.legacy_in_process
def test_run_skill_unknown_provenance_denied_before_executor(tmp_db):
    _seed_skill(tmp_db, "mystery")  # no declared provenance -> 'unknown'
    calls = []

    def executor(tname, targs, approval_cb):
        calls.append(tname)
        return "ok"

    res = skills.run_skill("mystery", executor, approval_cb=lambda *_: True, db=tmp_db)
    assert res.startswith("Denied:")
    assert "provenance" in res
    assert calls == []


@pytest.mark.fail_closed_boundary
def test_run_skill_trusted_but_broker_unavailable_still_denied(tmp_db):
    _seed_skill(tmp_db, "trusted", "user_direct")
    calls = []

    def executor(tname, targs, approval_cb):
        calls.append(tname)
        return "ok"

    res = skills.run_skill("trusted", executor, approval_cb=lambda *_: True, db=tmp_db)
    assert res.startswith("Denied:")
    assert calls == []


@pytest.mark.fail_closed_boundary
def test_caller_supplied_callback_never_counts_as_broker(tmp_db):
    _seed_skill(tmp_db, "trusted2", "user_direct")
    res = skills.run_skill("trusted2", lambda *_: "x", approval_cb=lambda *_: True, db=tmp_db)
    assert "broker-owned" in res
