"""Broker unit UID substitution (needed by PR #138's --expected-uid).

Dry-run and temp-directory tests only: nothing here runs systemctl for
real, enables a unit, or touches the shipped unit in the repo.
"""

from __future__ import annotations

import importlib.util
import types
from pathlib import Path

import pytest

MACUBUNTU = Path(__file__).resolve().parent.parent
TOOL = MACUBUNTU / "tools" / "install_broker_unit.py"

UNIT_WITH_PLACEHOLDER = """[Unit]
Description=broker
[Service]
ExecStart=/usr/bin/python -m celina_pkg.approval_broker_daemon \\
    --expected-uid SUBSTITUTE_SESSION_UID \\
    --decision-timeout 60
"""


def _load():
    spec = importlib.util.spec_from_file_location("install_broker_unit", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def source(tmp_path):
    src = tmp_path / "celina-approval-broker.service"
    src.write_text(UNIT_WITH_PLACEHOLDER, encoding="utf-8")
    return src


def test_dry_run_writes_nothing(source, tmp_path):
    m = _load()
    dest_dir = tmp_path / "dest"
    before = sorted(p.name for p in tmp_path.iterdir())
    out = m.install(source=source, dest_dir=dest_dir, uid=1000, enable=True, dry_run=True)
    assert out == dest_dir / "celina-approval-broker.service"
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert not dest_dir.exists(), "dry-run must have zero side effects"


def test_substitutes_real_uid(source, tmp_path):
    m = _load()
    dest_dir = tmp_path / "dest"
    dest = m.install(source=source, dest_dir=dest_dir, uid=1001, enable=False, dry_run=False)
    text = dest.read_text(encoding="utf-8")
    assert "--expected-uid 1001" in text
    assert "SUBSTITUTE_SESSION_UID" not in text
    # Shipped source is never edited in place.
    assert "SUBSTITUTE_SESSION_UID" in source.read_text(encoding="utf-8")


def test_unset_uid_is_refused(monkeypatch):
    m = _load()
    monkeypatch.delenv("CELINA_SESSION_UID", raising=False)
    with pytest.raises(m.InstallRefused):
        m.resolve_uid(None)
    rc = m.main(["--uid", "", "--dry-run"])
    assert rc == 2


def test_placeholder_or_nonnumeric_uid_is_refused(source, tmp_path):
    m = _load()
    with pytest.raises(m.InstallRefused):
        m.resolve_uid("SUBSTITUTE_SESSION_UID")
    with pytest.raises(m.InstallRefused):
        m.resolve_uid("alice")
    # A unit whose --expected-uid is bound to a non-numeric value refuses too.
    with pytest.raises(m.InstallRefused):
        m.render_unit("[Service]\nExecStart=/x --expected-uid bob\n", 1000)
    dest_dir = tmp_path / "dest"
    assert not dest_dir.exists()


def test_enable_runs_systemctl_only_after_clean_write(source, tmp_path):
    m = _load()
    calls = []

    def fake_runner(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    dest = m.install(
        source=source,
        dest_dir=tmp_path / "d",
        uid=1000,
        enable=True,
        dry_run=False,
        runner=fake_runner,
    )
    assert dest.exists()
    assert calls == [["systemctl", "--user", "enable", "--now", "celina-approval-broker.service"]]


def test_enable_failure_and_missing_systemctl_refuse(source, tmp_path):
    m = _load()

    def failing(cmd, **kw):
        return types.SimpleNamespace(returncode=1, stdout="", stderr="nope")

    with pytest.raises(m.InstallRefused):
        m.install(
            source=source,
            dest_dir=tmp_path / "d",
            uid=1000,
            enable=True,
            dry_run=False,
            runner=failing,
        )

    def missing(cmd, **kw):
        raise FileNotFoundError("systemctl")

    with pytest.raises((m.InstallRefused, FileNotFoundError)):
        m.install(
            source=source,
            dest_dir=tmp_path / "e",
            uid=1000,
            enable=True,
            dry_run=False,
            runner=missing,
        )


def test_main_dry_run_with_env_uid(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CELINA_SESSION_UID", "1002")
    rc = _load().main(["--source", str(source), "--dest-dir", str(tmp_path / "x"), "--dry-run"])
    assert rc == 0
    assert "1002" in capsys.readouterr().out
    assert not (tmp_path / "x").exists()


def test_repo_unit_has_no_placeholder_to_substitute():
    """On current main the shipped unit carries no placeholder; the tool
    must still render it unchanged apart from (absent) substitution."""
    m = _load()
    shipped = (MACUBUNTU / "system" / "systemd" / "celina-approval-broker.service").read_text(
        encoding="utf-8"
    )
    assert "SUBSTITUTE_SESSION_UID" not in shipped  # placeholder arrives with PR #138
    assert m.render_unit(shipped, 1000) == shipped
