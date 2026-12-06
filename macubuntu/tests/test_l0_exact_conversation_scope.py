"""The SQLite exact tier must not answer one conversation with another's answer.

`l0_cache.check()` is the production L0 lookup (router.py, in `ask()`), and it
runs *before* any history read. It used to key on normalized prompt text alone:

    norm_key = " ".join(text.strip().lower().split())

so the same prompt typed into a new chat was served the previous chat's answer,
with source `L0:exact` and no indication it came from somewhere else.

Measured before the fix, with a row written while serving conv-A:

    check("what is my bank balance")  ->  "BALANCE-FROM-CONV-A"  source L0:exact

`#144` added a conversation scope to the *in-memory* `L0Cache`
(`make_key(..., conversation_id=...)`) and to `invalidate_conversation()`, but
neither `check()` nor `store_exact()` took a conversation, and the production
call site passed none. So the reported defect was fixed one tier away from
where it is reachable. These tests pin the SQLite tier and the call site.

The pattern/math/schema tiers stay global on purpose: `2+2` has one answer and
does not depend on which conversation asked.
"""

from __future__ import annotations

import ast
import pathlib
import sys

import pytest

_CELINA_DIR = pathlib.Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import l0_cache  # noqa: E402

PROMPT = "what is my bank balance"


@pytest.fixture()
def db(tmp_path: pathlib.Path) -> pathlib.Path:
    return tmp_path / "l0_exact.db"


class TestExactTierScope:
    def test_identical_prompt_in_two_conversations_does_not_leak(self, db):
        """The reported defect: conv-B must not be served conv-A's answer."""
        l0_cache.store_exact(PROMPT, "BALANCE-FROM-CONV-A", conversation_id="conv-A", db_path=db)

        leaked = l0_cache.check(PROMPT, conversation_id="conv-B", db_path=db)
        assert leaked is None, (
            "conv-B was served a cached answer written while serving conv-A "
            f"(got {leaked.content!r} from {leaked.source}) — the exact tier is "
            "still keyed on prompt text alone"
        )

    def test_same_conversation_still_hits(self, db):
        """Scoping must not break the cache it exists to make safe."""
        l0_cache.store_exact(PROMPT, "BALANCE-FROM-CONV-A", conversation_id="conv-A", db_path=db)

        hit = l0_cache.check(PROMPT, conversation_id="conv-A", db_path=db)
        assert hit is not None, "a conversation can no longer read its own cached answer"
        assert hit.content == "BALANCE-FROM-CONV-A"
        assert hit.source == "L0:exact"

    def test_two_conversations_get_distinct_rows(self, db):
        """Two conversations, same prompt: two entries, not one overwritten."""
        l0_cache.store_exact(PROMPT, "A-ANSWER", conversation_id="conv-A", db_path=db)
        l0_cache.store_exact(PROMPT, "B-ANSWER", conversation_id="conv-B", db_path=db)

        assert l0_cache.check(PROMPT, conversation_id="conv-A", db_path=db).content == "A-ANSWER"
        assert l0_cache.check(PROMPT, conversation_id="conv-B", db_path=db).content == "B-ANSWER"

    def test_scoped_and_global_keys_do_not_collide(self, db):
        """A global write must not be readable by a scoped reader, or vice versa."""
        l0_cache.store_exact(PROMPT, "GLOBAL", db_path=db)
        assert l0_cache.check(PROMPT, conversation_id="conv-A", db_path=db) is None, (
            "an unscoped entry answered a scoped lookup"
        )

        l0_cache.store_exact(PROMPT, "SCOPED", conversation_id="conv-A", db_path=db)
        assert l0_cache.check(PROMPT, db_path=db).content == "GLOBAL", (
            "a scoped entry answered an unscoped lookup"
        )

    def test_key_is_not_ambiguous_between_id_and_prompt(self):
        """The separator must make (id, prompt) pairs unambiguous."""
        assert l0_cache.exact_key("a b", "c") != l0_cache.exact_key("b", "a c")
        assert l0_cache.exact_key("a-c", "b") != l0_cache.exact_key("a", "c-b")

    def test_math_tier_stays_global(self, db):
        """Correct by design: 2+2 is 4 in every conversation, no cache needed."""
        for cid in ("conv-A", "conv-B", None):
            hit = l0_cache.check("2+2", conversation_id=cid, db_path=db)
            assert hit is not None and hit.content == "4"
            assert hit.source.startswith("L0:")


class TestProductionCallSite:
    """A scoped API the router does not use fixes nothing."""

    def test_router_passes_conversation_id_to_l0_check(self):
        router_src = (_CELINA_DIR / "celina_pkg" / "router.py").read_text(encoding="utf-8")
        tree = ast.parse(router_src)

        calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "check"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "l0_cache"
        ]
        assert calls, "router.py no longer calls l0_cache.check() — did the wiring change?"

        for call in calls:
            passed = {kw.arg for kw in call.keywords}
            assert "conversation_id" in passed, (
                f"router.py:{call.lineno} calls l0_cache.check() without "
                "conversation_id — the exact tier goes back to being global"
            )
