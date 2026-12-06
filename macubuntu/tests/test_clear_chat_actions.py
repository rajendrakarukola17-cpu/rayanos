"""Clear-chat UI: three distinct operations, none of them silent or global.

The bug this pins: `island_ui._clear_chat()` called `clear_history()` with no
argument -- deleting every conversation on the host -- while showing the message
"Short-term conversation history cleared." It was latent only because nothing
called `start_conversation()`, so all turns lived in the one 'default' bucket.

These tests drive the handlers against a fake router so they run headless (no
GTK display needed), and separately assert on the source that the destructive
paths are wired to a confirmation.
"""

from __future__ import annotations

import ast
import pathlib
import re
import sys

import pytest

_CELINA_DIR = pathlib.Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg.memory import MemoryDB  # noqa: E402

_ISLAND_UI = _CELINA_DIR / "celina_pkg" / "island_ui.py"


# ---------------------------------------------------------------------------
# A fake router: the real one needs models, config and a long import chain,
# none of which is under test here.
# ---------------------------------------------------------------------------
class _FakeRouter:
    def __init__(self, db: MemoryDB, conversation_id: str = "conv-A") -> None:
        self.db = db
        self.conversation_id = conversation_id
        self.started = 0

    def start_conversation(self) -> str:
        self.started += 1
        self.conversation_id = f"conv-new-{self.started}"
        return self.conversation_id


class _FakeLabel:
    def __init__(self) -> None:
        self.text = ""

    def set_text(self, text: str) -> None:
        self.text = text


def _load_real_island_ui():
    """Import the REAL island_ui, not whatever `sys.modules` is holding.

    Other suites here stub `celina_pkg.island_ui` in `sys.modules` because a GTK
    window cannot be built headless. A plain `from celina_pkg import island_ui`
    inside a test therefore picks up the stub and the handlers vanish -- which
    is exactly how these tests passed alone and failed in the full run.

    The module uses relative imports, so it cannot be loaded by file path under
    a private name. Instead: evict any stub, import the genuine module, then put
    the stub back so this fixture cannot pollute the suites that rely on it.
    """
    import importlib
    import sys

    key = "celina_pkg.island_ui"
    real = sys.modules.get("_real_island_ui_for_tests")
    if real is not None:
        return real

    stubbed = sys.modules.pop(key, None)
    try:
        module = importlib.import_module(key)
    finally:
        if stubbed is not None:
            sys.modules[key] = stubbed

    source = pathlib.Path(module.__file__).name
    assert source == "island_ui.py", f"expected the real module, got {module.__file__}"
    sys.modules["_real_island_ui_for_tests"] = module
    return module


class _Island:
    """The handler methods, lifted straight out of island_ui so the UI cannot drift."""

    def __init__(self, router: _FakeRouter | None, confirm: bool) -> None:
        cls = _load_real_island_ui().DynamicIsland
        for name in ("_new_chat", "_clear_chat", "_reset_all_memory"):
            setattr(self, name, cls.__dict__[name].__get__(self, type(self)))
        # Lift the message constants too, so the assertions test the real text.
        for const in ("_SCOPED_CLEAR_MSG", "_GLOBAL_CLEAR_MSG"):
            setattr(self, const, getattr(cls, const))
        self._router = router
        self.response_label = _FakeLabel()
        self._confirm_answer = confirm

    # Override the GTK dialog: a modal dialog cannot run headless.
    def _confirm(self, title: str, body: str) -> bool:
        self.last_confirm_title = title
        self.last_confirm_body = body
        return self._confirm_answer


@pytest.fixture()
def db(tmp_path: pathlib.Path) -> MemoryDB:
    d = MemoryDB(tmp_path / "memory.db")
    d.add_message("user", "turn in A", conversation_id="conv-A")
    d.add_message("user", "turn in B", conversation_id="conv-B")
    return d


def _island(db: MemoryDB, confirm: bool) -> _Island:
    return _Island(_FakeRouter(db, "conv-A"), confirm)


class TestThreeOperations:
    def test_new_chat_deletes_nothing(self, db: MemoryDB):
        island = _island(db, confirm=False)

        island._new_chat(None)

        assert len(db.get_recent_messages(conversation_id="conv-A")) == 1, (
            "New chat deleted history — it must be non-destructive"
        )
        assert len(db.get_recent_messages(conversation_id="conv-B")) == 1
        assert island._router.started == 1, "New chat must mint a fresh conversation"
        assert "deleted" in island.response_label.text.lower()

    def test_clear_this_chat_leaves_other_conversations_intact(self, db: MemoryDB):
        island = _island(db, confirm=True)

        island._clear_chat(None)

        assert db.get_recent_messages(conversation_id="conv-A") == []
        assert len(db.get_recent_messages(conversation_id="conv-B")) == 1, (
            "clearing one conversation destroyed another — the call is not scoped"
        )

    def test_clear_this_chat_declined_deletes_nothing(self, db: MemoryDB):
        island = _island(db, confirm=False)

        island._clear_chat(None)

        assert len(db.get_recent_messages(conversation_id="conv-A")) == 1
        assert "nothing" in island.response_label.text.lower()

    def test_reset_all_is_the_only_global_path(self, db: MemoryDB):
        island = _island(db, confirm=True)

        island._reset_all_memory(None)

        assert db.get_recent_messages(conversation_id="conv-A") == []
        assert db.get_recent_messages(conversation_id="conv-B") == [], (
            "Reset all memory did not clear every conversation"
        )

    def test_reset_all_declined_deletes_nothing(self, db: MemoryDB):
        island = _island(db, confirm=False)

        island._reset_all_memory(None)

        assert len(db.get_recent_messages(conversation_id="conv-A")) == 1
        assert len(db.get_recent_messages(conversation_id="conv-B")) == 1


class TestDestructiveActionsAreConfirmed:
    def test_both_destructive_actions_ask_first(self, db: MemoryDB):
        island = _island(db, confirm=False)

        island._clear_chat(None)
        assert island.last_confirm_title, "Clear this chat ran without confirming"
        title = island.last_confirm_title

        island._reset_all_memory(None)
        assert island.last_confirm_title, "Reset all memory ran without confirming"

        # The confirmations must be distinguishable, not the same dialog.
        assert island.last_confirm_title != title, (
            "scoped and global deletes show the same confirmation text, so the "
            "user cannot tell which one they are approving"
        )

    def test_new_chat_does_not_confirm(self, db: MemoryDB):
        island = _island(db, confirm=False)
        island.last_confirm_title = ""

        island._new_chat(None)

        assert not getattr(island, "last_confirm_title", ""), (
            "New chat prompted for confirmation — it is non-destructive and a "
            "prompt here trains users to click through real destructive ones"
        )


class TestMessageHonesty:
    """The message must not claim more was cleared than was."""

    def test_scoped_message_admits_summaries_survive(self, db: MemoryDB):
        island = _island(db, confirm=True)
        island._clear_chat(None)
        text = island.response_label.text.lower()

        assert "summar" in text or "episode" in text, (
            "the post-clear message does not say that compacted summaries "
            "survive, so the user believes the chat is fully forgotten"
        )

    def test_no_message_claims_full_memory_erasure(self, db: MemoryDB):
        for handler in ("_clear_chat", "_reset_all_memory"):
            island = _island(db, confirm=True)
            getattr(island, handler)(None)
            text = island.response_label.text.lower()
            assert not re.search(r"\ball memory (cleared|deleted|erased)\b", text), (
                f"{handler} claims all memory was erased while episodes, "
                "knowledge triples and facts survive"
            )


class TestWiringInSource:
    """Guard the seams that a fake router cannot prove."""

    def _method_src(self, name: str) -> str:
        tree = ast.parse(_ISLAND_UI.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return ast.get_source_segment(_ISLAND_UI.read_text(encoding="utf-8"), node) or ""
        raise AssertionError(f"{name}() no longer exists in island_ui.py")

    def test_clear_chat_passes_a_conversation_id(self):
        """Inspect the Call node, not the text — the docstring mentions both forms."""
        tree = ast.parse(_ISLAND_UI.read_text(encoding="utf-8"))
        calls = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "clear_history"
        ]
        scoped = [c for c in calls if c.args or any(k.arg for k in c.keywords)]
        unscoped = [c for c in calls if not c.args and not c.keywords]
        assert scoped, "_clear_chat no longer passes a conversation id"
        # Any bare clear_history() must be the documented Reset-all fallback,
        # which passes None explicitly and lives in _reset_all_memory.
        bare = [c for c in unscoped if c.args or c.keywords]
        assert not bare, "a call site uses the unscoped global delete without None"

    def test_confirm_dialog_defaults_to_cancel(self):
        src = self._method_src("_confirm")
        assert "CANCEL" in src, (
            "the confirmation dialog does not default to Cancel — Enter on a "
            "destructive prompt would delete"
        )

    def test_reset_uses_only_the_dedicated_global_method(self):
        """Inspect Call nodes, not text — the docstring mentions clear_history()."""
        src = _ISLAND_UI.read_text(encoding="utf-8")
        tree = ast.parse(src)
        method = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name == "_reset_all_memory"
        )
        calls = [
            n
            for n in ast.walk(method)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        ]
        attrs = [c.func.attr for c in calls]
        assert "clear_all_history" in attrs, "reset must call the dedicated global method"
        assert "clear_history" not in attrs, (
            "reset must not reach the global delete through clear_history() -- "
            "with a mandatory conversation_id that would silently target the "
            "wrong scope or raise"
        )

    def test_handlers_exist(self):
        tree = ast.parse(_ISLAND_UI.read_text(encoding="utf-8"))
        names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for name in ("_new_chat", "_clear_chat", "_reset_all_memory", "_confirm"):
            assert name in names, f"{name}() is missing from island_ui.py"
