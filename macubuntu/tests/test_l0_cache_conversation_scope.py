"""The L0 response cache must be scoped to a conversation, and clearable.

Two defects, measured before the fix:

  1. **No conversation in the key.** `make_key()` covered messages, gear and
     model only. The router builds `messages` as a *single* user turn for the
     tier-1/tier-2 paths, so the key is effectively the prompt text -- two
     different conversations asking the same question shared one answer.

  2. **Clearing did not touch the cache.** After `clear_history("conv-A")`
     the database row count went 1 -> 0, and the very next request for the
     same prompt was still answered from the L0 entry created before the
     clear. "Cleared" was only half true.

Correcting the record on the original finding: it claimed `gear`, `model`,
`tools_enabled`, `user_id` and `conversation_id` were all missing. `gear` and
`model` were already there -- verified present in the signature and proven to
produce different keys. The test below pins that so the claim cannot quietly
regress into the docs again.
"""

import pathlib

import pytest

from celina_pkg.l0_cache import L0Cache
from celina_pkg.memory import MemoryDB

PROMPT = [{"role": "user", "content": "what is my bank balance"}]


class TestKeyScope:
    def test_same_prompt_in_two_conversations_produces_different_keys(self):
        """The cross-conversation collision: one prompt, two chats, one answer."""
        cache = L0Cache()
        k_a = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id="conv-A")
        k_b = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id="conv-B")

        assert k_a != k_b, (
            "two conversations share an L0 key for the same prompt -- "
            "one conversation's answer will be served to the other"
        )

    def test_omitting_the_scope_keeps_the_previous_global_behaviour(self):
        """Unscoped callers must not change meaning under them."""
        cache = L0Cache()
        assert cache.make_key(messages=PROMPT, gear="fast", model="m") == cache.make_key(
            messages=PROMPT, gear="fast", model="m", conversation_id=None
        )

    def test_gear_and_model_were_already_in_the_key(self):
        """Correcting the finding: these were never missing."""
        cache = L0Cache()
        assert cache.make_key(messages=PROMPT, gear="fast") != cache.make_key(
            messages=PROMPT, gear="deep"
        ), "gear must discriminate"
        assert cache.make_key(messages=PROMPT, model="a") != cache.make_key(
            messages=PROMPT, model="b"
        ), "model must discriminate"

    def test_a_scoped_hit_does_not_leak_into_another_conversation(self):
        cache = L0Cache()
        k_a = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id="conv-A")
        cache.store(k_a, {"message": {"content": "balance 42"}}, conversation_id="conv-A")

        k_b = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id="conv-B")
        assert cache.lookup(k_b) is None, "conv-B read conv-A's cached answer"


class TestInvalidation:
    def test_invalidate_drops_only_the_named_conversation(self):
        cache = L0Cache()
        for conv in ("conv-A", "conv-B"):
            key = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id=conv)
            cache.store(key, {"message": {"content": conv}}, conversation_id=conv)

        assert cache.invalidate_conversation("conv-A") == 1

        still_there = cache.make_key(
            messages=PROMPT, gear="fast", model="m", conversation_id="conv-B"
        )
        assert cache.lookup(still_there) is not None, "conv-B was evicted along with conv-A"

    def test_invalidate_reports_zero_when_nothing_is_scoped(self):
        cache = L0Cache()
        assert cache.invalidate_conversation("nobody") == 0

    def test_the_scope_marker_is_not_returned_to_callers(self):
        """Bookkeeping must not appear in the response the caller asked for."""
        cache = L0Cache()
        key = cache.make_key(messages=PROMPT, conversation_id="conv-A")
        cache.store(key, {"message": {"content": "x"}}, conversation_id="conv-A")

        hit = cache.lookup(key)
        assert hit is not None
        assert "_conversation_id" not in hit
        assert hit == {"message": {"content": "x"}}


class TestClearAlsoEvicts:
    """End-to-end: the leak that made "cleared" only half true."""

    def test_clearing_a_conversation_stops_its_cached_answer_being_served(
        self, tmp_path: pathlib.Path, monkeypatch
    ):
        from celina_pkg import l0_cache as l0_module

        cache = L0Cache()
        monkeypatch.setattr(l0_module, "get_l0_cache", lambda: cache)

        db = MemoryDB(tmp_path / "m.db")
        try:
            db.add_message("user", PROMPT[0]["content"], conversation_id="conv-A")

            key = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id="conv-A")
            cache.store(key, {"message": {"content": "balance 42"}}, conversation_id="conv-A")
            assert cache.lookup(key) is not None, "precondition: it is cached"

            db.clear_history("conv-A")

            assert cache.lookup(key) is None, (
                "the cleared conversation is still answered from the L0 cache"
            )
        finally:
            db.close()

    def test_clearing_one_conversation_leaves_anothers_cache_intact(
        self, tmp_path: pathlib.Path, monkeypatch
    ):
        from celina_pkg import l0_cache as l0_module

        cache = L0Cache()
        monkeypatch.setattr(l0_module, "get_l0_cache", lambda: cache)

        db = MemoryDB(tmp_path / "m.db")
        try:
            keys = {}
            for conv in ("conv-A", "conv-B"):
                db.add_message("user", PROMPT[0]["content"], conversation_id=conv)
                k = cache.make_key(messages=PROMPT, gear="fast", model="m", conversation_id=conv)
                cache.store(k, {"message": {"content": conv}}, conversation_id=conv)
                keys[conv] = k

            db.clear_history("conv-A")

            assert cache.lookup(keys["conv-A"]) is None
            assert cache.lookup(keys["conv-B"]) is not None, (
                "clearing conv-A evicted conv-B's cache entry"
            )
        finally:
            db.close()


class TestRouterUsesTheScope:
    """Source gate: the scoped key is worthless if the router never passes it."""

    def test_router_passes_conversation_id_to_make_key(self):
        import celina_pkg.router as router_module

        src = pathlib.Path(router_module.__file__).read_text(encoding="utf-8")
        idx = src.index("l0_key = _l0_mem_cache.make_key(")
        call = src[idx : idx + 400]
        assert "conversation_id=l0_conversation_id" in call, (
            "router builds an unscoped L0 key again"
        )
