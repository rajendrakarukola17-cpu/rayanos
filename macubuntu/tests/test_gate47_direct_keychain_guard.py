"""Unsupported keychain flows deny before secrets or input are accessed."""

import pytest
pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import automation, keychain_login


def test_autofill_denies_before_lookup_or_callback(monkeypatch):
    calls = []
    monkeypatch.setattr(keychain_login, "lookup_saved_login", lambda *_: calls.append("lookup") or ("user", "fixture-secret"))
    monkeypatch.setattr(keychain_login.tools, "open_url_safe", lambda *_: calls.append("open"))
    monkeypatch.setattr(automation, "type_keychain_secret_approved", lambda **_: calls.append("type"))
    result = keychain_login.fill_saved_login("github", approval_cb=lambda *_: calls.append("approval") or True)
    assert "denied" in result.lower()
    assert calls == []
    assert "fixture-secret" not in result


def test_direct_keychain_type_reports_denial_without_actuation(monkeypatch):
    calls = []
    monkeypatch.setattr(automation, "_exec_type", lambda *a, **kw: calls.append("type") or "ok")
    monkeypatch.setattr(automation, "_exec_hotkey", lambda *a, **kw: calls.append("key") or "ok")
    ok, message = automation.type_keychain_secret_approved("user", "fixture-secret")
    assert not ok and "denied" in message.lower()
    assert calls == [] and "fixture-secret" not in message


def test_keychain_type_does_not_report_denied_subaction_as_success(monkeypatch):
    # This override exercises result handling with fake input only, not authorization.
    monkeypatch.setattr(automation, "_broker_owned_input_executor_available", lambda: True)
    monkeypatch.setattr(automation, "_exec_type", lambda *a, **kw: "Denied: fake executor")
    monkeypatch.setattr(automation, "_exec_hotkey", lambda *_: pytest.fail("unexpected hotkey"))
    ok, message = automation.type_keychain_secret_approved("user", "fixture-secret")
    assert not ok and message == "Denied: fake executor"


def test_keychain_type_stops_before_secret_when_tab_is_denied(monkeypatch):
    # Fake executor covers the partial-failure branch, without typing anything.
    calls = []
    monkeypatch.setattr(automation, "_broker_owned_input_executor_available", lambda: True)
    monkeypatch.setattr(automation, "_exec_type", lambda text, **kw: calls.append(text) or "typed")
    monkeypatch.setattr(automation, "_exec_hotkey", lambda *_: "Denied: fake tab")
    ok, message = automation.type_keychain_secret_approved("user", "fixture-secret")
    assert not ok and message == "Denied: fake tab"
    assert calls == ["user"]


@pytest.mark.parametrize("entry", ["lookup", "list", "save"])
def test_keychain_direct_helpers_deny_before_command(monkeypatch, entry):
    calls = []
    monkeypatch.setattr(keychain_login.shutil, "which", lambda *_: calls.append("which") or "/fake")
    monkeypatch.setattr(keychain_login.command_runner, "run_command", lambda *a, **kw: calls.append("command"))
    monkeypatch.setattr(keychain_login.subprocess, "run", lambda *a, **kw: calls.append("subprocess"))
    if entry == "lookup":
        with pytest.raises(PermissionError, match="broker"):
            keychain_login.lookup_saved_login("github")
    elif entry == "list":
        with pytest.raises(PermissionError, match="broker"):
            keychain_login.list_saved_services()
    else:
        ok, message = keychain_login.save_login_to_keyring("github", "user", "fixture-secret")
        assert not ok and "denied" in message.lower() and "fixture-secret" not in message
    assert calls == []


@pytest.mark.parametrize("args", [["github"], ["--list"]])
def test_cli_denies_before_prompt(monkeypatch, capsys, args):
    calls = []
    monkeypatch.setattr("builtins.input", lambda *_: calls.append("input") or "user")
    monkeypatch.setattr(keychain_login.getpass, "getpass", lambda *_: calls.append("getpass") or "fixture-secret")
    monkeypatch.setattr(keychain_login, "list_saved_services", lambda: calls.append("list") or [])
    monkeypatch.setattr(keychain_login, "save_login_to_keyring", lambda *_: calls.append("save") or (True, "ok"))
    assert keychain_login.main(args) != 0
    assert "denied" in capsys.readouterr().out.lower()
    assert calls == []


def test_autofill_dry_run_does_not_access_keyring(monkeypatch):
    monkeypatch.setattr(keychain_login, "lookup_saved_login", lambda *_: pytest.fail("lookup"))
    assert "Dry-Run" in keychain_login.fill_saved_login("github", dry_run=True)
