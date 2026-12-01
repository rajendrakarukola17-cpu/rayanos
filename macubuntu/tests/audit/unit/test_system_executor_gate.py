"""The broker-owned system executor gate must actually refuse.

Before this file, nothing in the suite asserted the deny path. Every test either
patched `_broker_owned_system_executor_available` to `True` or failed because the
gate returned `False` -- so the gate could have been deleted and no test would
have noticed.

The gate is what stands between an untrusted callback and real system mutation,
so both directions are pinned here:

  * closed -> helpers refuse, and they refuse with a reason
  * open   -> helpers proceed to the real implementation

`tests/audit/unit/conftest.py` opens the gate by default for this directory.
Tests below opt back into the closed state with `deny_system_executor`.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from celina_pkg import tools

if TYPE_CHECKING:
    from pathlib import Path

DENIED = "Denied: trusted broker-owned system executor is unavailable."


def test_gate_defaults_to_closed_in_process() -> None:
    """The production default must be closed, not merely gated by a flag."""
    # conftest opens the gate for this directory, so read the real source of
    # truth instead of the patched attribute.
    module = importlib.reload(importlib.import_module("celina_pkg.tools"))
    try:
        assert module._broker_owned_system_executor_available() is False  # noqa: SLF001
    finally:
        importlib.reload(module)


@pytest.mark.usefixtures("deny_system_executor")
def test_clipboard_write_is_refused_when_gate_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gate-closed write returns the denial, and does not run the command."""
    run = MagicMock(returncode=0)
    monkeypatch.setattr(tools.shutil, "which", lambda _cmd: "/usr/bin/wl-copy")
    monkeypatch.setattr(tools.subprocess, "run", run)

    result = tools.set_clipboard("secret")

    assert result == DENIED
    run.assert_not_called()


@pytest.mark.usefixtures("deny_system_executor")
def test_detached_launch_is_refused_when_gate_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gate-closed launch returns False and never spawns a process."""
    popen = MagicMock()
    monkeypatch.setattr(tools.shutil, "which", lambda _cmd: "/usr/bin/xdg-open")
    monkeypatch.setattr(tools.subprocess, "Popen", popen)

    assert tools.launch_detached(["xdg-open", "https://example.com"]) is False
    popen.assert_not_called()


def test_gate_open_lets_the_real_implementation_run(
    allow_system_executor: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the gate open the same call reaches the underlying command."""
    assert allow_system_executor is None
    run = MagicMock(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(tools.shutil, "which", lambda _cmd: "/usr/bin/wl-copy")
    monkeypatch.setattr(tools.subprocess, "run", run)

    result = tools.set_clipboard("hello")

    assert result != DENIED
    run.assert_called_once()


def test_denial_message_is_specific() -> None:
    """The refusal names the reason, so an operator can act on it."""
    assert "broker-owned system executor" in DENIED
    assert DENIED.startswith("Denied:")
