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


def test_shipped_unit_placeholder_renders_from_execstart():
    """Post-#138 the shipped unit DOES carry the placeholder, on the
    ExecStart line; rendering binds it there and nowhere else."""
    m = _load()
    shipped = (MACUBUNTU / "system" / "systemd" / "celina-approval-broker.service").read_text(
        encoding="utf-8"
    )
    # The placeholder is in the shipped unit, on the ExecStart argument.
    assert "SUBSTITUTE_SESSION_UID" in shipped
    exec_lines = [ln for ln in shipped.splitlines() if ln.startswith("ExecStart=")]
    assert exec_lines, "shipped unit must have an ExecStart line"
    rendered = m.render_unit(shipped, 1000)
    # Bound on the ExecStart line, placeholder gone everywhere.
    assert "--expected-uid 1000" in rendered
    assert "SUBSTITUTE_SESSION_UID" not in rendered
    assert m._exec_start_value(rendered) == "1000"

    # The header comment (which mentions --expected-uid in prose) is
    # byte-for-byte unchanged by the render.
    def comments(text: str) -> list[str]:
        return [ln for ln in text.splitlines() if ln.lstrip().startswith("#")]

    assert comments(rendered) == comments(shipped)
    assert "# --expected-uid is REQUIRED" in rendered


# --- Regression: PR #138's real unit text ---------------------------------
# Verbatim copy of celina-approval-broker.service from PR #138 (whose
# header comment mentions --expected-uid in prose at "# --expected-uid is
# REQUIRED ...", long before the real argument on the wrapped ExecStart
# line). render_unit once split on that first comment occurrence, read
# "is", and refused to install the very unit this tool exists for.

REAL_138_UNIT = "# Celina approval broker — SEPARATE PROCESS TRUST BOUNDARY (GATE47, WP2)\n#\n# !!! DEFAULT-OFF. NOTHING IN THIS REPOSITORY ENABLES, INSTALLS OR STARTS THIS UNIT. !!!\n# The installer does not reference it. Enabling it is a deliberate, reviewed,\n# per-host action by the owner:\n#\n#   1. Install Celina per its normal flow (this unit is not part of it).\n#   2. Create the launcher environment file, mode 0600, owner-only:\n#        install -m 0600 /dev/null ~/.config/celina/approval-broker.env\n#        printf 'CELINA_BROKER_UI_SECRET=%s\\n' \"$(openssl rand -hex 32)\" \\\n#          > ~/.config/celina/approval-broker.env\n#   3. Decide which trusted actions (if any) this host may dispatch. The\n#      default ships with ZERO registered actions — every request denies.\n#      A reviewed actions module may be installed mode 0600 under\n#      ~/.config/celina/approval-broker-actions.py and wired below.\n#   4. Hand the same CELINA_BROKER_UI_SECRET to the trusted approval-UI\n#      process out of band (its own unit/drop-in), NEVER to the router.\n#   5. systemctl --user daemon-reload\n#      systemctl --user enable --now celina-approval-broker.service\n#\n# Zero actions registered by default = the broker authorizes NOTHING.\n# This unit is not production verification. Verify on the target host first\n# (peer-UID checks, socket modes, audit chain, UI shows full payloads).\n#\n# --expected-uid is REQUIRED and has no fallback: the daemon refuses to start\n# without it rather than compare every caller against its own UID (which would\n# authorize any same-UID process unconditionally). It must name the desktop\n# session UID this broker serves. The value below is a placeholder: substitute\n# the real UID when you review and wire this unit. Leaving it wrong is\n# fail-closed - every command peer is rejected.\n\n[Unit]\nDescription=Celina approval broker (separate-process trust boundary, default-off)\nDocumentation=file:///usr/share/doc/celina/GATE47_APPROVAL_SECURITY_DESIGN.md\nAfter=default.target\n\n[Service]\nType=simple\nEnvironment=PYTHONPATH=%h/.local/share/celina/app\n# Never root. Same UID as the desktop session is required by SO_PEERCRED checks.\nEnvironmentFile=-%h/.config/celina/approval-broker.env\nUMask=0077\n\n# No network at all: the broker speaks AF_UNIX only.\n# NOTE: systemd *user* managers reject several capability/namespace directives\n# (218/CAPABILITIES); this unit follows the shipped user-unit convention\n# (see stages/00-preflight & tests/test_audit_p0_p1_fixes.py). The daemon\n# itself only opens AF_UNIX sockets and its audit log; it loads the reviewed\n# actions module read-only. Verify the deployed unit on the host.\nPrivateNetwork=true\nRestrictAddressFamilies=AF_UNIX\nRestrictNamespaces=true\nNoNewPrivileges=true\nRestrictSUIDSGID=true\nRestrictRealtime=true\nLockPersonality=true\nMemoryDenyWriteExecute=true\n\n# ReadWritePaths limits state writes where the user manager permits it.\nReadWritePaths=%h/.local/state/celina\nProtectProc=invisible\nProtectClock=true\nProtectHostname=true\nProtectKernelTunables=true\nProtectKernelModules=true\nProtectKernelLogs=true\nProtectControlGroups=true\n\n# Core dumps can carry secrets.\nLimitCORE=0\n\n# ExecStart line is a placeholder until the owner explicitly opts in and wires\n# the reviewed actions module (or leaves --actions-module out for deny-all).\n# The Celina venv provides celina-approval-broker; substitute the actual path.\n# WITHOUT the launcher environment (CELINA_BROKER_UI_SECRET) this daemon exits\n# immediately with status 2 and authorizes nothing — that is the intended\n# default-off outcome.\nExecStart=%h/.local/share/celina/venv/bin/python -m celina_pkg.approval_broker_daemon \\\n    --command-socket %h/.local/state/celina/approval-broker-cmd.sock \\\n    --ui-socket %h/.local/state/celina/approval-broker-ui.sock \\\n    --audit-log %h/.local/state/celina/approval-audit.jsonl \\\n    --expected-uid SUBSTITUTE_SESSION_UID \\\n    --decision-timeout 60\nRestart=on-failure\nRestartSec=5\n\n# Deliberately NO [Install] section: `systemctl --user enable` refuses this\n# unit until the owner adds one (and reviews actions.module + env file).\n# Starting it by hand is always possible for testing; auto-start is not.\n"


def test_render_138_real_unit_text():
    m = _load()
    rendered = m.render_unit(REAL_138_UNIT, 1000)
    assert "SUBSTITUTE_SESSION_UID" not in rendered
    assert "--expected-uid 1000" in rendered
    assert m._exec_start_value(rendered) == "1000"


def test_comment_mentioning_expected_uid_is_ignored():
    m = _load()
    unit = (
        "# --expected-uid is REQUIRED and has no fallback\n"
        "[Service]\n"
        "ExecStart=/usr/bin/x \\\n"
        "    --expected-uid SUBSTITUTE_SESSION_UID \\\n"
        "    --decision-timeout 60\n"
    )
    rendered = m.render_unit(unit, 1002)
    assert "--expected-uid 1002" in rendered
    assert m._exec_start_value(rendered) == "1002"


def test_only_comment_mentioning_expected_uid_refuses():
    m = _load()
    unit = "# --expected-uid is REQUIRED\n[Service]\nExecStart=/usr/bin/x --foo\n"
    with pytest.raises(m.InstallRefused):
        m.render_unit(unit, 1000)


def test_install_138_unit_into_temp_dir():
    m = _load()
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src.service"
        src.write_text(REAL_138_UNIT, encoding="utf-8")
        dest = m.install(
            source=src,
            dest_dir=Path(td) / "dest",
            uid=1003,
            enable=False,
            dry_run=False,
        )
        text = dest.read_text(encoding="utf-8")
        exec_lines = [
            ln
            for ln in text.splitlines()
            if "--expected-uid" in ln and not ln.lstrip().startswith("#")
        ]
        assert any("1003" in ln for ln in exec_lines), exec_lines
        assert "SUBSTITUTE_SESSION_UID" not in text
