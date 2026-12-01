"""Clipboard history stays unavailable until a trusted secret-handling flow exists."""

import importlib
from unittest.mock import MagicMock

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import gear0_clipboard as clipboard


def test_import_does_not_read_local_clipboard_history(monkeypatch):
    calls = []
    monkeypatch.setattr(clipboard.Path, "exists", lambda *_: calls.append("exists") or True)
    monkeypatch.setattr(clipboard.Path, "read_text", lambda *a, **k: calls.append("read") or "fixture-secret")
    importlib.reload(clipboard)
    assert calls == []
    assert list(clipboard._CLIPBOARD) == []


def test_direct_history_load_and_add_do_not_touch_storage(monkeypatch):
    path = MagicMock()
    monkeypatch.setattr(clipboard, "_HISTORY_PATH", path)
    clipboard._CLIPBOARD.clear()
    clipboard._init_clipboard()
    with pytest.raises(PermissionError, match="broker"):
        clipboard.clipboard_add("fixture-secret")
    assert list(clipboard._CLIPBOARD) == []
    assert path.mock_calls == []


def test_history_and_paste_do_not_reveal_legacy_in_memory_content():
    clipboard._CLIPBOARD.clear()
    clipboard._CLIPBOARD.append("fixture-secret")
    try:
        assert "denied" in clipboard.clipboard_history().lower()
        assert clipboard.clipboard_paste_last() is None
        result = clipboard.gear0_clipboard_execute("history", "show clipboard history")
        assert "denied" in result.lower() and "fixture-secret" not in result
    finally:
        clipboard._CLIPBOARD.clear()
