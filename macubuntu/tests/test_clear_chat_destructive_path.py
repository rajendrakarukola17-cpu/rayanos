"""The "clear chat" button must never silently wipe every conversation.

`MemoryDB.clear_history()` with no argument is a host-wide delete. That is a
legitimate action, but it is not what a button labelled "clear this chat" means
-- and `island_ui._clear_chat()` used to call exactly that while setting the
label to "Short-term conversation history cleared."

The damage was latent rather than visible: nothing called `start_conversation()`,
so every turn on the machine lived in the single 'default' bucket and a global
delete *looked* like a scoped one. The moment a second conversation existed, the
button would destroy it. These tests pin the call site so that cannot come back,
and pin the API contract that makes the two actions distinguishable.
"""

from __future__ import annotations

import ast
import pathlib
import sys

import pytest

_CELINA_DIR = pathlib.Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg.memory import MemoryDB  # noqa: E402

_ISLAND_UI = _CELINA_DIR / "celina_pkg" / "island_ui.py"


@pytest.fixture()
def db(tmp_path: pathlib.Path) -> MemoryDB:
    return MemoryDB(tmp_path / "memory.db")


class TestClearHistoryContract:
    def test_scoped_clear_leaves_other_conversations_alone(self, db: MemoryDB):
        db.add_message("user", "hello from A", conversation_id="conv-A")
        db.add_message("user", "hello from B", conversation_id="conv-B")

        removed = db.clear_history("conv-A")

        assert removed >= 1
        assert db.get_recent_messages(conversation_id="conv-A") == []
        assert len(db.get_recent_messages(conversation_id="conv-B")) == 1, (
            "clearing conv-A destroyed conv-B — the scoped clear is not scoped"
        )

    def test_unscoped_clear_is_still_available_as_the_explicit_opt_in(self, db: MemoryDB):
        db.add_message("user", "hello from A", conversation_id="conv-A")
        db.add_message("user", "hello from B", conversation_id="conv-B")

        db.clear_history()

        assert db.get_recent_messages(conversation_id="conv-A") == []
        assert db.get_recent_messages(conversation_id="conv-B") == []

    def test_return_value_distinguishes_cleared_from_empty(self, db: MemoryDB):
        db.add_message("user", "one", conversation_id="conv-A")
        assert db.clear_history("conv-A") == 1
        assert db.clear_history("conv-A") == 0, (
            "a second clear must report 0 so the UI can say 'nothing to clear' "
            "instead of claiming it deleted something"
        )


class TestDestructiveUiPath:
    """An API that is scoped is no defence if the button does not use it."""

    def _clear_chat_call_args(self) -> list[ast.Call]:
        tree = ast.parse(_ISLAND_UI.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_clear_chat":
                return [
                    call
                    for call in ast.walk(node)
                    if isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "clear_history"
                ]
        raise AssertionError("island_ui._clear_chat() no longer exists")

    def test_clear_chat_passes_a_conversation_id(self):
        calls = self._clear_chat_call_args()
        assert calls, "_clear_chat no longer clears history — did the wiring change?"

        for call in calls:
            assert call.args or any(kw.arg for kw in call.keywords), (
                f"island_ui.py:{call.lineno} calls clear_history() with no "
                "argument, which deletes EVERY conversation on the host while "
                "the UI reports that only the current chat was cleared"
            )

    def test_clear_chat_starts_a_fresh_conversation(self):
        tree = ast.parse(_ISLAND_UI.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_clear_chat":
                src = ast.dump(node)
                assert "start_conversation" in src, (
                    "island_ui._clear_chat() clears the current conversation but "
                    "does not start a new one, so the next turn appends to the "
                    "conversation that was just emptied"
                )
                return
        raise AssertionError("island_ui._clear_chat() no longer exists")
