"""Agent 4 (R2): the multi-turn context guard must actually be wired up.

`dispatch.dispatch()` refuses to sleep the Main Brain when `multi_turn=True`,
because sleeping it loses the context that is the only reason to escalate to it
at all. That guard is tested and works.

It never ran. Both `escalate()` call sites in the router passed the literal
`multi_turn=False`, chosen because that method had no view of conversation
state. The consequence: on an 8 GB machine, a request that arrives mid-
conversation can sleep the Main Brain to make room for a specialist, and the
next turn of that conversation has lost its history.

These tests pin the wiring rather than the guard:

  * a fresh conversation is single-turn, so sleeping is allowed;
  * a conversation with history is multi-turn, so it must not be;
  * `escalate()` forwards the value it is given (it always did -- this is the
    guard against a future refactor quietly dropping it again).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import router as R  # noqa: E402


class _Db:
    """Minimal stand-in for the memory database's history reader."""

    def __init__(self, history: list[dict[str, str]]):
        self._history = history
        self.calls: list[dict[str, object]] = []

    def get_recent_messages(self, **kwargs):
        self.calls.append(dict(kwargs))
        return list(self._history)


class _Router:
    """Only the attributes `_has_conversation_history` is expected to touch."""

    db = _Db([])
    # A real `CelinaRouter` exposes this as a property; the guard reads it
    # directly now that the attribute genuinely exists on the class. Omitting
    # it here would make the double unfaithful in exactly the way that hid the
    # original defect: a `getattr(..., "default")` fallback made a missing
    # property look like a working one.
    conversation_id = "default"


class TestConversationHistoryDetection:
    def test_fresh_conversation_is_single_turn(self):
        router = _Router()
        router.db = _Db([])
        assert R._has_conversation_history(router) is False, (
            "a conversation with no history must be single-turn; claiming "
            "otherwise would block every specialist load on a fresh session"
        )

    def test_conversation_with_history_is_multi_turn(self):
        router = _Router()
        router.db = _Db(
            [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}]
        )
        assert R._has_conversation_history(router) is True, (
            "the guard exists precisely for this case: sleeping the Main Brain "
            "here loses the history the user is relying on"
        )

    def test_detection_failure_is_treated_as_multi_turn(self):
        """Fail closed: if we cannot tell, do not risk the user's context."""

        class Broken:
            def get_recent_messages(self, **kwargs):
                raise RuntimeError("db gone")

        router = _Router()
        router.db = Broken()
        assert R._has_conversation_history(router) is True, (
            "a database error must not be read as 'no history' -- that is the "
            "direction that silently destroys context"
        )

    def test_missing_db_is_single_turn(self):
        """A router with no database cannot be holding context."""
        router = _Router()
        router.db = None
        assert R._has_conversation_history(router) is False


class TestEscalateForwardsMultiTurn:
    def test_escalate_passes_multi_turn_through_to_dispatch(self):
        import celina_pkg.dispatch as D

        captured: dict[str, object] = {}
        real = D.dispatch

        def spy(briefing, brain, **kwargs):
            captured.update(kwargs)
            return real(briefing, brain, **kwargs)

        R._agent4_dispatch.dispatch = spy
        try:
            R.escalate(
                "fix my traceback",
                None,
                None,
                multi_turn=True,
                runner=lambda spec, briefing: (_ for _ in ()).throw(RuntimeError("no model")),
            )
        finally:
            R._agent4_dispatch.dispatch = real

        assert captured.get("multi_turn") is True, (
            f"escalate() dropped multi_turn before dispatch saw it: {captured}"
        )

    def test_both_escalate_call_sites_compute_multi_turn(self):
        """The literal `multi_turn=False` must be gone from the router.

        This is the actual regression: the two call sites hardcoded the value
        that disables the guard. Asserting on the source is blunt, but it is
        the only way to prove a call site was changed -- and the alternative is
        that a future edit silently reintroduces the default.
        """
        import re

        source = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        literals = re.findall(r"multi_turn\s*=\s*(True|False)", source)
        assert literals == [], (
            "router.py still hardcodes multi_turn at a call site; the "
            f"conversation guard cannot work: {literals}"
        )


# -- Review round 2, item 5 ---------------------------------------------------


class TestHistoryIsSessionScoped:
    """Item 5: `get_recent_messages()` had no session filter.

    The query was `SELECT ... FROM conversations ORDER BY id DESC LIMIT ?` with
    no predicate, so a brand-new conversation inherited every prior turn. That
    made `_has_conversation_history()` true for a fresh conversation, so
    `dispatch` was told `multi_turn=True` and refused to free RAM for a request
    that had no context to lose.

    It also means the new conversation was *shown* the old one's turns, which is
    worse: the model answered a new session with another session's content.
    """

    def _db(self, tmp_path):
        from celina_pkg.memory import MemoryDB

        return MemoryDB(str(tmp_path / "memory.db"))

    def test_a_new_conversation_does_not_inherit_the_old_one(self, tmp_path):
        db = self._db(tmp_path)
        db.add_message("user", "OLD: my rent went up", conversation_id="old")
        db.add_message("assistant", "OLD reply", conversation_id="old")

        db.add_message("user", "NEW: hello", conversation_id="new")

        recent = db.get_recent_messages(limit=10, conversation_id="new")
        contents = [m["content"] for m in recent]
        assert contents == ["NEW: hello"], (
            f"a new conversation was given the previous one's turns: {contents}"
        )

    def test_history_within_a_conversation_is_returned_in_order(self, tmp_path):
        db = self._db(tmp_path)
        for role, text in (
            ("user", "first"),
            ("assistant", "second"),
            ("user", "third"),
        ):
            db.add_message(role, text, conversation_id="c1")

        contents = [m["content"] for m in db.get_recent_messages(limit=10, conversation_id="c1")]
        assert contents == ["first", "second", "third"], contents

    def test_limit_applies_within_the_conversation(self, tmp_path):
        db = self._db(tmp_path)
        for i in range(6):
            db.add_message("user", f"turn{i}", conversation_id="c1")
        db.add_message("user", "other-session", conversation_id="c2")

        contents = [m["content"] for m in db.get_recent_messages(limit=2, conversation_id="c1")]
        assert contents == ["turn4", "turn5"], contents

    def test_unscoped_call_still_returns_everything(self, tmp_path):
        """Guard: existing callers that pass no scope must keep working."""
        db = self._db(tmp_path)
        db.add_message("user", "a", conversation_id="c1")
        db.add_message("user", "b", conversation_id="c2")

        contents = [m["content"] for m in db.get_recent_messages(limit=10)]
        assert contents == ["a", "b"], contents

    def test_guard_uses_the_current_conversation_only(self, tmp_path):
        """The dispatch-facing consequence."""

        class ScopedDb:
            def __init__(self, db, conversation_id):
                self.db = db
                self.conversation_id = conversation_id

            def get_recent_messages(self, **kwargs):
                return self.db.get_recent_messages(conversation_id=self.conversation_id, **kwargs)

        db = self._db(tmp_path)
        db.add_message("user", "old turn", conversation_id="old")

        router = _Router()
        router.db = ScopedDb(db, "new")
        assert R._has_conversation_history(router) is False, (
            "a fresh conversation was reported as multi-turn because an "
            "unrelated earlier conversation existed in the same database"
        )

        db.add_message("user", "new turn", conversation_id="new")
        assert R._has_conversation_history(router) is True

    def test_router_history_reads_are_scoped(self):
        """Both history reads must pass a conversation id, or the fix is inert."""
        import re

        source = (CELINA_ROOT / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        # Each call as a block: from the call to the first `)` at the same or
        # lower indent. A non-greedy `.*?\)` is not usable here because the
        # first call spans many lines.
        blocks = re.findall(
            r"get_recent_messages\((?:[^()]|\([^()]*\))*\)[^\n]*(?:\n[^\n]*)?",
            source,
        )
        assert len(blocks) >= 2, f"expected at least 2 history reads, found {len(blocks)}"
        unscoped = [
            b for b in blocks if "conversation_id" not in b and "unscoped-fallback" not in b
        ]
        assert unscoped == [], (
            "these history reads are unscoped, so a new conversation inherits "
            f"the previous one's turns: {unscoped}"
        )


class TestThePropertyExistsOnTheRealClass:
    """The scoping is only real if `CelinaRouter` actually has the attribute.

    Every site that reads the conversation id used to be written as
    `getattr(self, "conversation_id", "default")`. That default made a
    *missing* property indistinguishable from a working one: with the
    definition sitting inside `_agent4_available_ram_gb()` after `return 0.0`
    (valid Python, never executed) the class had no `conversation_id` at all,
    and every read silently returned `'default'`.

    A mock cannot catch that -- it is the real class that was broken. So this
    class asserts against `CelinaRouter` itself, and against a real `MemoryDB`
    round-trip rather than a dict stand-in.
    """

    def test_the_attribute_is_defined_on_the_class_not_only_an_instance(self):
        from celina_pkg.router import CelinaRouter

        assert hasattr(CelinaRouter, "conversation_id"), (
            "CelinaRouter.conversation_id is missing. It was defined inside "
            "module-level `_agent4_available_ram_gb()` below `return 0.0`, so "
            "it was dead code and every history read fell back to 'default'."
        )
        assert "conversation_id" in CelinaRouter.__dict__, (
            "the property must live on the class body, not be injected onto "
            "instances; a per-instance attribute would not exist for a router "
            "built with __new__"
        )
        assert isinstance(CelinaRouter.__dict__["conversation_id"], property)

    def test_the_property_reads_the_instance_value(self):
        from celina_pkg.router import CelinaRouter

        router = CelinaRouter.__new__(CelinaRouter)
        router._conversation_id = "conv-A"
        assert router.conversation_id == "conv-A"

    def test_a_router_without_init_defaults_honestly(self):
        from celina_pkg.router import CelinaRouter

        router = CelinaRouter.__new__(CelinaRouter)
        assert router.conversation_id == "default", (
            "a router built with __new__ has no _conversation_id; it must "
            "still answer rather than raise from inside a history read"
        )

    def test_history_does_not_leak_across_conversations_in_a_real_db(self, tmp_path):
        """The end-to-end property: a new conversation starts empty."""
        from celina_pkg.memory import MemoryDB

        db = MemoryDB(tmp_path / "scoped.db")
        try:
            db.add_message("user", "hello from A", conversation_id="conv-A")
            db.add_message("assistant", "reply to A", conversation_id="conv-A")

            in_a = db.get_recent_messages(limit=10, conversation_id="conv-A")
            in_b = db.get_recent_messages(limit=10, conversation_id="conv-B")

            assert [m["content"] for m in in_a] == ["hello from A", "reply to A"]
            assert in_b == [], (
                "a new conversation must not inherit the previous one's turns; "
                "if it does, `multi_turn` is true for a request with no context "
                "and the 8 GB rule refuses to sleep the Main Brain forever"
            )
        finally:
            db.close()

    def test_the_guard_agrees_with_a_real_router_and_a_real_db(self, tmp_path):
        from celina_pkg.memory import MemoryDB
        from celina_pkg.router import CelinaRouter

        db = MemoryDB(tmp_path / "guard.db")
        try:
            router = CelinaRouter.__new__(CelinaRouter)
            router.db = db
            router._conversation_id = "conv-A"

            assert R._has_conversation_history(router) is False, (
                "a brand-new conversation must be single-turn"
            )

            db.add_message("user", "first turn", conversation_id="conv-A")
            assert R._has_conversation_history(router) is True, (
                "with a turn recorded for this conversation the guard must "
                "report multi-turn so the Main Brain is not slept"
            )

            router._conversation_id = "conv-B"
            assert R._has_conversation_history(router) is False, (
                "conversation B must not see conversation A's history; this is "
                "the leak the missing property caused"
            )
        finally:
            db.close()
