"""`clear_history()` must be able to clear ONE conversation, not the whole host.

Before this, `MemoryDB.clear_history()` issued a bare `DELETE FROM
conversations` with no predicate. `island_ui._clear_chat()` called it while
displaying "Short-term conversation history cleared." -- so pressing that
button destroyed every conversation on the machine.

That was invisible because nothing ever called `start_conversation()`, so all
turns lived in the single 'default' bucket and "delete everything" and "delete
mine" happened to be the same set. The moment conversation scoping is actually
used, the same call silently deletes other people's chats.

These tests pin both halves of the contract:

  * scoped   -- `clear_history("conv-A")` removes conv-A and leaves conv-B
  * explicit -- `clear_history()` with no argument still clears everything,
                because "reset all local memory" is a real action and changing
                what it does without saying so would be its own bug

The no-argument path is deliberately still global. `island_ui` has NOT been
switched to the scoped call -- that is gated on the owner's decision about what
"clear" should mean (turns only, or derived knowledge too). See
macubuntu/docs/DESIGN_CLEAR_CHAT.md.
"""

import pathlib
import sqlite3

import pytest

from celina_pkg.memory import MemoryDB


@pytest.fixture()
def db(tmp_path: pathlib.Path):
    store = MemoryDB(tmp_path / "memory.db")
    yield store
    store.close()


def _rows(store: MemoryDB, conversation_id: str) -> int:
    return store._conn.execute(
        "SELECT COUNT(*) FROM conversations WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()[0]


def _total(store: MemoryDB) -> int:
    return store._conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]


def _seed(store: MemoryDB) -> None:
    store.add_message("user", "alpha one", conversation_id="conv-A")
    store.add_message("user", "alpha two", conversation_id="conv-A")
    store.add_message("user", "beta one", conversation_id="conv-B")


class TestScopedClear:
    def test_clearing_one_conversation_leaves_the_others_intact(self, db):
        """The regression: conv-B must survive clearing conv-A."""
        _seed(db)
        assert _rows(db, "conv-A") == 2
        assert _rows(db, "conv-B") == 1

        db.clear_history("conv-A")

        assert _rows(db, "conv-A") == 0, "the cleared conversation should be empty"
        assert _rows(db, "conv-B") == 1, (
            "conv-B was destroyed by clearing conv-A -- clear_history is still global"
        )
        assert _total(db) == 1

    def test_scoped_clear_returns_the_number_of_rows_removed(self, db):
        """Callers need to tell 'cleared 2 turns' from 'nothing was there'."""
        _seed(db)
        assert db.clear_history("conv-A") == 2
        assert db.clear_history("conv-A") == 0, "a second clear removes nothing"

    def test_clearing_an_unknown_conversation_deletes_nothing(self, db):
        """A typo'd id must be a no-op, not a licence to delete everything."""
        _seed(db)

        assert db.clear_history("does-not-exist") == 0

        assert _rows(db, "conv-A") == 2
        assert _rows(db, "conv-B") == 1

    def test_scoped_clear_is_not_confused_by_string_coercion(self, db):
        """The column is TEXT; a non-string id must not fall through to global."""
        _seed(db)
        assert db.clear_history(12345) == 0
        assert _total(db) == 3, "a non-matching id must not widen the delete"


class TestUnscopedClearStaysExplicit:
    def test_no_argument_still_clears_everything(self, db):
        """Preserved on purpose: 'reset all memory' must keep working.

        This is the behaviour that made the bug invisible, so it is pinned
        rather than removed -- it is the *default* that is dangerous, not the
        operation.
        """
        _seed(db)

        db.clear_history()

        assert _total(db) == 0

    def test_no_argument_and_a_named_conversation_are_distinguishable(self, db):
        """Same method, different blast radius -- the argument decides."""
        _seed(db)
        db.clear_history("conv-A")
        assert _total(db) == 1, "scoped call touched only one conversation"

        db.clear_history()
        assert _total(db) == 0, "unscoped call still clears the lot"


class TestTheSqlHasAPredicate:
    """Source gates -- fail if the predicate is ever dropped again."""

    def _source(self) -> str:
        import celina_pkg.memory as memory_module

        return pathlib.Path(memory_module.__file__).read_text(encoding="utf-8")

    def test_scoped_delete_has_a_where_clause(self):
        src = self._source()
        assert "DELETE FROM conversations WHERE conversation_id = ?" in src, (
            "the scoped delete lost its WHERE clause"
        )

    def test_bare_delete_is_not_the_only_path(self):
        """A bare DELETE must exist only behind the conversation_id-is-None branch."""
        src = self._source()
        start = src.index("def clear_history")
        body = src[start : start + 2200]
        assert 'self._conn.execute("DELETE FROM conversations")' in body
        assert "if conversation_id is None:" in body, (
            "the bare DELETE is no longer gated on an explicit no-argument call"
        )
        # The WHERE clause must appear in the same method.
        assert "WHERE conversation_id = ?" in body
