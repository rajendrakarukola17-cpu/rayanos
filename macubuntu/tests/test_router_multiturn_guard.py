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
    """Only the attribute `_has_conversation_history` is expected to touch."""

    db = _Db([])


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
        router.db = _Db([{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}])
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
