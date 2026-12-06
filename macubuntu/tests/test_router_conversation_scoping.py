"""PR B: conversation scoping must actually isolate sessions.

`MemoryDB.get_recent_messages()` has been scoped by `conversation_id` since the
multi-turn guard landed, and `CelinaRouter` reads through
`self.conversation_id`. The *writes* did not match: the Tier-0 reflex branches
called `self.db.add_message("user", clean)` with no scope at all, so every turn
landed in the literal `'default'` conversation no matter which conversation the
router was serving.

The consequence was not merely cosmetic. A turn written to `'default'` could
not be read back through the scoped read, so the conversation that produced it
appeared to have no history -- and separately, its content was injected into
whatever conversation *was* named `'default'`. Reads and writes disagreed.

Worse, nothing in the codebase ever assigned `_conversation_id`. It was set to
`"default"` in `__init__` and never changed, so the whole machine shared one
conversation and a "new chat" inherited every prior turn.

These tests use a **real `CelinaRouter` and a real `MemoryDB` on disk** -- not
doubles -- because the bug lived in the gap between the two: the router passed
no scope and the database silently defaulted. A double would have reproduced
the default instead of exposing it.

The Tier-0 path is reached the way `ask()` reaches it: L0 is neutralised (it
intercepts "time"-shaped prompts before Tier 0) and the response cache is
replaced with a miss. Everything else -- the router, the database, the reflex
handlers, the SQL -- is real.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import l0_cache  # noqa: E402
from celina_pkg import memory  # noqa: E402
from celina_pkg import router as R  # noqa: E402


class _NoCache:
    """A cache that always misses, so `ask()` reaches routing."""

    def get(self, *_a, **_k):
        return None

    def put(self, *_a, **_k):
        return None

    @staticmethod
    def clear():
        return None


@pytest.fixture()
def real_router(tmp_path, monkeypatch):
    """A real CelinaRouter over a real on-disk MemoryDB, pinned to Tier 0."""
    db = memory.MemoryDB(str(tmp_path / "memory.db"))
    r = R.CelinaRouter(db=db)
    r.cache = _NoCache()
    # L0 answers "time"-shaped prompts before Tier 0 runs. Neutralise it so the
    # reflex branches under test are actually reached.
    monkeypatch.setattr(l0_cache, "check", lambda *_a, **_k: None)
    return r, db


def _rows(db):
    """Every conversation row, as (role, content, conversation_id)."""
    rows = db._conn.execute(
        "SELECT role, content, conversation_id FROM conversations ORDER BY id"
    ).fetchall()
    return [(r["role"], r["content"], r["conversation_id"]) for r in rows]


class TestTier0WritesAreScoped:
    """The four call sites: router.py:2642, 2643, 2660, 2661."""

    def test_fast_intent_turn_is_written_to_the_current_conversation(self, real_router):
        r, db = real_router
        r.conversation_id = "CONV-B"

        reply, source = r.ask("time")

        assert source == "instant", (
            f"expected the Tier-0 instant-intent branch, got {source!r}; the "
            "test would otherwise assert nothing about the scoped write"
        )
        assert reply

        rows = _rows(db)
        assert rows, "no conversation rows were written at all"
        got = {cid for _role, _content, cid in rows}
        assert got == {"CONV-B"}, (
            "Tier-0 writes were not scoped to the conversation being served: "
            f"rows landed in {sorted(got)}, expected only 'CONV-B'"
        )

    def test_the_conversation_can_read_back_its_own_turn(self, real_router):
        """The defect this fix exists for: write and scoped read disagreed."""
        r, db = real_router
        r.conversation_id = "CONV-B"

        r.ask("time")

        history = db.get_recent_messages(limit=10, conversation_id="CONV-B")
        contents = [m["content"] for m in history]
        assert contents, (
            "the conversation could not read back the turn it just produced -- "
            "the write went somewhere else"
        )
        assert contents[0] == "time"
        assert len(contents) == 2, contents

    def test_an_unscoped_write_does_not_pollute_default(self, real_router):
        """Guards the reason isolation matters: cross-session content leakage."""
        r, db = real_router
        r.conversation_id = "CONV-B"

        r.ask("time")

        leaked = db.get_recent_messages(limit=10, conversation_id="default")
        assert leaked == [], (
            "a turn from CONV-B was readable from the 'default' conversation, "
            f"so another session would be shown it: {leaked}"
        )

    def test_both_roles_are_scoped(self, real_router):
        """A user turn scoped and its assistant reply unscoped is still a leak."""
        r, db = real_router
        r.conversation_id = "CONV-B"

        r.ask("time")

        roles = {(role, cid) for role, _content, cid in _rows(db)}
        assert roles == {("user", "CONV-B"), ("assistant", "CONV-B")}, (
            f"the user/assistant pair was split across conversations: {sorted(roles)}"
        )


class TestStartConversation:
    """Nothing minted a conversation id before this; 'default' was terminal."""

    def test_start_conversation_changes_the_id(self, real_router):
        r, _db = real_router
        before = r.conversation_id
        after = r.start_conversation()

        assert after != before, "start_conversation returned the same id"
        assert r.conversation_id == after, "the property did not follow the mint"
        assert after != "default", "a new conversation was given the shared default"
        assert after.strip(), "the minted id was empty"

    def test_two_conversations_do_not_share_history(self, real_router):
        """The end-to-end isolation guarantee, through the real router."""
        r, db = real_router

        first = r.start_conversation()
        r.ask("time")
        first_history = db.get_recent_messages(limit=10, conversation_id=first)
        assert first_history, "the first conversation recorded nothing"

        second = r.start_conversation()
        assert second != first

        assert db.get_recent_messages(limit=10, conversation_id=second) == [], (
            "a brand-new conversation was handed the previous conversation's "
            "turns -- this is the leak the scoping exists to prevent"
        )

        r.ask("time")
        second_history = db.get_recent_messages(limit=10, conversation_id=second)
        assert second_history, "the second conversation recorded nothing"

        still_first = db.get_recent_messages(limit=10, conversation_id=first)
        assert still_first == first_history, (
            "turns in the second conversation changed the first one's history"
        )

    def test_minted_ids_are_unique(self, real_router):
        r, _db = real_router
        ids = {r.start_conversation() for _ in range(50)}
        assert len(ids) == 50, f"start_conversation collided: {len(ids)} unique of 50"

    def test_blank_id_is_refused(self, real_router):
        """Collapsing two conversations onto one id is the failure mode."""
        r, _db = real_router
        original = r.conversation_id
        for bad in ("", "   ", "\t\n"):
            with pytest.raises(ValueError):
                r.conversation_id = bad
        assert r.conversation_id == original, "a rejected id still changed the state"

    def test_non_string_id_is_refused(self, real_router):
        r, _db = real_router
        with pytest.raises(ValueError):
            r.conversation_id = 42  # type: ignore[assignment]

    def test_explicit_id_survives_a_turn(self, real_router):
        """A caller restoring a session must still be on it after a turn."""
        r, _db = real_router
        r.conversation_id = "restored-session-7"

        r.ask("time")

        assert r.conversation_id == "restored-session-7", (
            "the router changed conversation mid-session"
        )


class TestNoUnscopedWritesRemain:
    """A source gate, so a future call site cannot quietly reintroduce this."""

    def test_every_add_message_call_passes_a_conversation_id(self):
        source = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        lines = source.splitlines()

        offenders = []
        for i, line in enumerate(lines, start=1):
            if ".add_message(" not in line or line.lstrip().startswith("#"):
                continue
            # Collect the full call: the opening line plus continuation lines
            # until parentheses balance.
            chunk, depth = [], 0
            for follow in lines[i - 1 :]:
                chunk.append(follow)
                depth += follow.count("(") - follow.count(")")
                if depth <= 0:
                    break
            if "conversation_id=" not in "".join(chunk):
                offenders.append(f"{i}: {line.strip()}")

        assert not offenders, (
            "add_message() called without conversation_id= -- the row will land "
            "in the shared 'default' conversation:\n  " + "\n  ".join(offenders)
        )
