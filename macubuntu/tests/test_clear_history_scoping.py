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
  * mandatory -- `clear_history()` with no argument raises before any delete

The low-level API has no global-delete path. The UI uses the scoped call, and a
future administrative "reset all" feature must be a separately named,
explicitly confirmed operation.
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


class TestMessageScopeIsMandatory:
    def test_missing_scope_fails_at_the_api_boundary(self, db):
        with pytest.raises(TypeError):
            db.add_message("user", "unscoped")
        assert _total(db) == 0

    def test_blank_scope_is_rejected(self, db):
        with pytest.raises(ValueError):
            db.add_message("user", "blank", conversation_id="  ")
        assert _total(db) == 0


class TestUnscopedClearIsRejected:
    def test_no_argument_fails_before_deleting_anything(self, db):
        _seed(db)
        with pytest.raises(TypeError):
            db.clear_history()
        assert _total(db) == 3

    def test_empty_scope_is_rejected(self, db):
        _seed(db)
        with pytest.raises(ValueError):
            db.clear_history("   ")
        assert _total(db) == 3


class TestClearAllHistory:
    """T4: the separately-named global opt-in (`clear_all_history`)."""

    def test_clear_all_history_removes_every_conversation(self, db, tmp_path, monkeypatch):
        from celina_pkg import l0_cache as l0_module

        # keep the test away from the real XDG cache db
        monkeypatch.setattr(l0_module, "_default_l0_db", lambda: tmp_path / "nope.db")
        _seed(db)
        assert db.clear_all_history() == 3
        assert _total(db) == 0

    def test_clear_all_history_evicts_the_l0_exact_tier(self, db, tmp_path, monkeypatch):
        """'Reset all memory' must also drop cached answers, scoped and legacy."""
        import celina_pkg.l0_cache as l0
        from celina_pkg import l0_cache as l0_module

        exact_db = tmp_path / "l0_exact.db"
        monkeypatch.setattr(l0_module, "_default_l0_db", lambda: exact_db)
        l0.store_exact("what is my bank balance", "100", conversation_id="conv-A", db_path=exact_db)
        l0.store_exact("what is my bank balance", "42", db_path=exact_db)

        cache = l0.L0Cache()
        monkeypatch.setattr(l0_module, "get_l0_cache", lambda: cache)
        key = cache.make_key(
            messages=[{"role": "user", "content": "what is my bank balance"}],
            gear="fast",
            model="m",
            conversation_id="conv-A",
        )
        cache.store(key, {"message": {"content": "100"}}, conversation_id="conv-A")

        _seed(db)
        db.clear_all_history()

        assert _total(db) == 0
        assert cache.lookup(key) is None, "in-memory L0 entry survived the global clear"
        assert l0.check("what is my bank balance", conversation_id="conv-A", db_path=exact_db) is None
        assert l0.check("what is my bank balance", db_path=exact_db) is None

    def test_scoped_clear_evicts_that_conversations_exact_rows_only(self, db, tmp_path, monkeypatch):
        import celina_pkg.l0_cache as l0
        from celina_pkg import l0_cache as l0_module

        exact_db = tmp_path / "l0_exact.db"
        monkeypatch.setattr(l0_module, "_default_l0_db", lambda: exact_db)
        l0.store_exact("what is my bank balance", "100", conversation_id="conv-A", db_path=exact_db)
        l0.store_exact("what is my bank balance", "999", conversation_id="conv-B", db_path=exact_db)

        _seed(db)
        db.clear_history("conv-A")

        assert l0.check("what is my bank balance", conversation_id="conv-A", db_path=exact_db) is None, (
            "the cleared conversation is still answered from the L0 exact tier"
        )
        assert l0.check("what is my bank balance", conversation_id="conv-B", db_path=exact_db).content == "999"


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

    def test_clear_has_no_bare_delete_path(self):
        """A clear operation must always contain a conversation predicate."""
        src = self._source()
        # Scope to the clear_history method exactly (ast, not a fixed window --
        # clear_all_history legitimately holds the one bare DELETE, being the
        # separately-named global opt-in).
        import ast

        tree = ast.parse(src)
        method = next(
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef)
            and any(
                isinstance(m, ast.FunctionDef) and m.name == "clear_history" for m in n.body
            )
        )
        fn = next(m for m in method.body if isinstance(m, ast.FunctionDef) and m.name == "clear_history")
        body = ast.get_source_segment(src, fn) or ""
        assert 'execute("DELETE FROM conversations")' not in body, (
            "clear_history regained a bare host-wide DELETE"
        )
        # The WHERE clause must appear in the same method.
        assert "WHERE conversation_id = ?" in body

    def test_bare_delete_exists_only_in_clear_all_history(self):
        """The single bare DELETE must live in the separately-named opt-in."""
        src = self._source()
        assert src.count('execute("DELETE FROM conversations")') == 1, (
            "expected exactly one bare DELETE, in clear_all_history only"
        )
        start = src.index("def clear_all_history")
        assert 'execute("DELETE FROM conversations")' in src[start : start + 2000]
