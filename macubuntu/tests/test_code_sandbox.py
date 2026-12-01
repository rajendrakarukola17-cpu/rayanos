"""
Regression tests for Update 17: Sandboxed Code Execution Tool (code_sandbox).

Tests cover:
  - Empty code rejection
  - Catastrophic command blocking
  - Missing approval callback denial
  - Python sandbox execution (mocked)
  - Bash sandbox execution (mocked)
  - Timeout handling
  - Output cap enforcement
  - Language validation
  - Approval gating flow
  - systemd-run celina-sandbox.slice command builder
  - systemd-available headless fallback
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Ensure celina_pkg is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "macubuntu" / "features" / "celina"))

from celina_pkg import code_sandbox  # noqa: E402


def test_empty_code_rejected():
    """Empty code should return an error, not execute."""
    result = code_sandbox.code_sandbox("", language="python", approval_cb=lambda *a, **k: True)
    assert "Error: Empty code snippet." in result


def test_empty_code_bash_rejected():
    """Empty bash code should return an error."""
    result = code_sandbox.code_sandbox("", language="bash", approval_cb=lambda *a, **k: True)
    assert "Error: Empty code snippet." in result


def test_catastrophic_python_blocked():
    """rm -rf / in Python should be blocked."""
    code = "import os; os.system('rm -rf /')"
    result = code_sandbox.code_sandbox(code, language="python", approval_cb=lambda *a, **k: True)
    assert "Blocked: Code matched catastrophic safety denylist." in result


def test_catastrophic_bash_blocked():
    """rm -rf /* in bash should be blocked."""
    code = "rm -rf /*"
    result = code_sandbox.code_sandbox(code, language="bash", approval_cb=lambda *a, **k: True)
    assert "Blocked: Code matched catastrophic safety denylist." in result


def test_missing_approval_denied():
    """Without approval_cb, execution should be denied."""
    result = code_sandbox.code_sandbox("print(1+1)", language="python", approval_cb=None)
    assert "Denied: Sandboxed code execution requires interactive user approval." in result


def test_unsupported_language():
    """Unsupported language should return an error."""
    result = code_sandbox.code_sandbox("print(1)", language="javascript", approval_cb=lambda *a, **k: True)
    assert "Error: Unsupported language" in result


@pytest.fixture
def fake_sandbox_approval(monkeypatch):
    """Test only the sandbox runner; this fake is not an approval authority."""
    def request(_tool, _args, callback, **_kwargs):
        if callback is None or not callback("test fixture", "test fixture"):
            return None, "Cancelled by user."
        return object(), None
    monkeypatch.setattr(code_sandbox.approval, "request_bound_approval", request)
    monkeypatch.setattr(code_sandbox.approval, "verify_and_consume", lambda *_args, **_kwargs: (True, ""))


def test_mocked_python_execution_success(fake_sandbox_approval):
    """Successful Python execution should return output with exit=0 tag."""
    code = "print(42)"
    mock_cb = MagicMock(return_value=True)
    with patch.object(code_sandbox.shutil, "which", return_value="/usr/bin/bwrap"), patch.object(code_sandbox.command_runner, "run_command") as mock_run:
        mock_run.return_value = MagicMock(stdout="42\n", stderr="", returncode=0, timed_out=False)
        result = code_sandbox.code_sandbox(code, language="python", timeout=5, approval_cb=mock_cb)
        assert "Verified OK (exit=0)" in result
        assert "42" in result


@pytest.mark.parametrize("code", [
    "raise ValueError('test error')",
    "import time; time.sleep(100)",
    "print('x' * 5000)",
])
def test_missing_bwrap_denies_execution_without_running_command(code, monkeypatch, fake_sandbox_approval):
    """The three formerly fail-open cases must not call a runner without bwrap."""
    monkeypatch.setattr(code_sandbox, "_ALLOW_UNSANDBOXED", False)
    monkeypatch.setattr(code_sandbox, "_systemd_run_available", lambda: False)
    with patch.object(code_sandbox.shutil, "which", return_value=None), patch.object(
        code_sandbox.command_runner, "run_command"
    ) as mock_run:
        result = code_sandbox.code_sandbox(code, language="python", timeout=5, approval_cb=lambda *_: True)
    assert "bwrap-unavailable" in result
    assert "Sandboxed code execution is disabled" in result
    mock_run.assert_not_called()


@pytest.mark.parametrize("result,expected", [
    (MagicMock(stdout="", stderr="ValueError: test error", returncode=1, timed_out=False), "ValueError"),
    (MagicMock(stdout="", stderr="", returncode=124, timed_out=True), "timed out"),
    (MagicMock(stdout="x" * 5000, stderr="", returncode=0, timed_out=False), "[truncated"),
])
def test_mocked_python_runner_results(result, expected, monkeypatch, fake_sandbox_approval):
    """Retain runner-output unit coverage with a simulated available bwrap."""
    monkeypatch.setattr(code_sandbox, "_systemd_run_available", lambda: False)
    with patch.object(code_sandbox.shutil, "which", return_value="/usr/bin/bwrap"), patch.object(
        code_sandbox.command_runner, "run_command", return_value=result
    ) as mock_run:
        output = code_sandbox.code_sandbox("print(1)", approval_cb=lambda *_: True)
    assert expected in output
    mock_run.assert_called_once()


def test_mocked_bash_execution_success(fake_sandbox_approval):
    """Successful bash execution should return output."""
    code = "echo hello"
    mock_cb = MagicMock(return_value=True)
    with patch.object(code_sandbox.shutil, "which", return_value="/usr/bin/bwrap"), patch.object(code_sandbox.command_runner, "run_command") as mock_run:
        mock_run.return_value = MagicMock(stdout="hello\n", stderr="", returncode=0, timed_out=False)
        result = code_sandbox.code_sandbox(code, language="bash", timeout=5, approval_cb=mock_cb)
        assert "Verified OK (exit=0)" in result
        assert "hello" in result


def test_approval_denied():
    """When approval_cb returns False, execution should be denied/cancelled."""
    code = "print(1)"
    mock_cb = MagicMock(return_value=False)
    result = code_sandbox.code_sandbox(code, language="python", timeout=5, approval_cb=mock_cb)
    assert "Denied" in result or "denied" in result.lower() or "cancelled" in result.lower() or "refus" in result.lower()


def test_code_sandbox_is_callable():
    """code_sandbox should be a callable function."""
    assert callable(code_sandbox.code_sandbox)


def test_build_systemd_run_bwrap_prefix_uses_celina_sandbox_slice():
    """systemd-run prefix must wrap bwrap under celina-sandbox.slice."""
    prefix = code_sandbox._build_systemd_run_bwrap_prefix()
    assert prefix[:4] == ["systemd-run", "--user", "--quiet", "--scope"]
    assert "--slice=celina-sandbox.slice" in prefix
    assert "--" in prefix  # separator before bwrap


def test_build_systemd_run_bwrap_prefix_custom_slice():
    """Custom slice name is honored."""
    prefix = code_sandbox._build_systemd_run_bwrap_prefix(slice_name="custom.slice")
    assert "--slice=custom.slice" in prefix


def test_bwrap_python_cmd_prepends_systemd_prefix():
    """When systemd_prefix is provided, it is prepended to the bwrap command."""
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "snippet.py"
        script.write_text("print(1)\n", encoding="utf-8")
        prefix = ["systemd-run", "--user", "--quiet", "--scope", "--slice=celina-sandbox.slice", "--"]
        cmd = code_sandbox._build_bwrap_python_cmd(script, 5, systemd_prefix=prefix)
        assert cmd[:len(prefix)] == prefix
        assert "bwrap" in cmd[len(prefix)]


def test_bwrap_bash_cmd_prepends_systemd_prefix():
    """When systemd_prefix is provided, it is prepended to the bwrap command."""
    prefix = ["systemd-run", "--user", "--quiet", "--scope", "--slice=celina-sandbox.slice", "--"]
    cmd = code_sandbox._build_bwrap_bash_cmd("echo hi", systemd_prefix=prefix)
    assert cmd[:len(prefix)] == prefix
    assert "bwrap" in cmd[len(prefix)]


def test_bwrap_cmd_without_systemd_prefix():
    """Without systemd_prefix, the command starts directly with bwrap."""
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "snippet.py"
        script.write_text("print(1)\n", encoding="utf-8")
        cmd = code_sandbox._build_bwrap_python_cmd(script, 5)
        assert cmd[0] == "bwrap"
        assert "systemd-run" not in cmd


def test_systemd_run_available_fallback_headless(monkeypatch):
    """_systemd_run_available returns False when no DBUS_SESSION_BUS_ADDRESS."""
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    assert code_sandbox._systemd_run_available() is False


def test_bwrap_python_cmd_no_ro_bind_root():
    """bwrap Python cmd must NOT use --ro-bind / / (leaks /etc, /var, /opt)."""
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "snippet.py"
        script.write_text("print(1)\n", encoding="utf-8")
        work = Path(td) / "work"
        work.mkdir()
        cmd = code_sandbox._build_bwrap_python_cmd(script, 5, work_dir=work)
        assert "--ro-bind" in cmd, "bwrap cmd should have --ro-bind entries"
        # Find all --ro-bind sources
        ro_sources = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--ro-bind" and i + 1 < len(cmd)]
        assert "/" not in ro_sources, "--ro-bind / / must NOT be present (leaks host root)"
        # Should have minimal runtime dirs instead
        assert any(s in ("/usr", "/bin", "/lib") for s in ro_sources), \
            "Should bind minimal runtime dirs instead of /"


def test_bwrap_bash_cmd_mounts_workdir():
    """bwrap Bash cmd must bind the real workdir at /tmp/work (not HOME=/tmp/work without mount)."""
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "bash_work"
        work.mkdir()
        cmd = code_sandbox._build_bwrap_bash_cmd("echo hi", work_dir=work)
        assert "--bind" in cmd or "--ro-bind" in cmd, "bwrap cmd should bind workdir"
        bind_sources = [cmd[i + 1] for i, a in enumerate(cmd) if a in ("--bind", "--ro-bind") and i + 1 < len(cmd)]
        assert str(work.resolve()) in bind_sources, \
            f"Workdir {work.resolve()} must be bind-mounted into sandbox"




def test_mocked_bash_workdir_exists_until_runner_returns(monkeypatch, fake_sandbox_approval):
    """The bind source must remain present throughout execution."""
    monkeypatch.setattr(code_sandbox, "_systemd_run_available", lambda: False)
    monkeypatch.setattr(code_sandbox.shutil, "which", lambda *a, **k: "/usr/bin/bwrap")
    seen = []
    def run(cmd, **kwargs):
        work = Path(cmd[cmd.index("--bind") + 1])
        assert work.is_dir()
        seen.append(work)
        return MagicMock(stdout="ok", stderr="", returncode=0, timed_out=False)
    monkeypatch.setattr(code_sandbox.command_runner, "run_command", run)
    result = code_sandbox.code_sandbox("echo ok", language="bash", approval_cb=lambda *_: True)
    assert "Verified OK" in result
    assert len(seen) == 1 and not seen[0].exists()

@pytest.fixture
def live_bwrap(tmp_path, monkeypatch):
    """Run the real sandbox; only approval is faked, not the bwrap process."""
    if shutil.which("bwrap") is None:
        pytest.skip("bwrap is not installed")
    if shutil.which("unshare") is None:
        pytest.fail("unshare is required to determine user-namespace availability")
    probe = subprocess.run(["unshare", "--user", "--map-root-user", "true"],
                           capture_output=True, text=True, timeout=10, check=False)
    if probe.returncode:
        if "operation not permitted" in probe.stderr.lower() or "permission denied" in probe.stderr.lower():
            pytest.skip("unprivileged user namespaces are unavailable or blocked")
        pytest.fail(f"Unexpected user namespace probe failure: {probe.stderr}")
    home = tmp_path / "host-home"
    home.mkdir()
    marker = home / "host-secret-marker"
    marker.write_text("host-only", encoding="utf-8")
    monkeypatch.setattr(code_sandbox.config, "HOME", home)
    monkeypatch.setattr(code_sandbox, "_systemd_run_available", lambda: False)
    # Isolate sandbox behavior from the separate approval-authority tests.
    monkeypatch.setattr(code_sandbox.approval, "request_bound_approval", lambda *a, **k: (object(), None))
    monkeypatch.setattr(code_sandbox.approval, "verify_and_consume", lambda *a, **k: (True, ""))
    return marker


def test_live_bwrap_python_isolation(live_bwrap):
    """Exercise real bwrap mounts/network, not approval or a mocked runner."""
    code = f"""
import errno, os, socket
assert not os.path.exists({str(live_bwrap)!r})
assert not os.path.exists('/etc/passwd')
try:
    fd = os.open('/gate48-root-write-probe', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except OSError as exc:
    assert exc.errno == errno.EROFS, exc
else:
    os.close(fd)
    os.unlink('/gate48-root-write-probe')
    raise AssertionError('sandbox root was writable')
try:
    fd = os.open('/usr/gate48-write-probe', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except OSError as exc:
    assert exc.errno == errno.EROFS, exc
else:
    os.close(fd)
    raise AssertionError('runtime bind was writable')
with open('/proc/net/route', encoding='utf-8') as f:
    assert not f.read().splitlines()[1:]
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(1)
assert s.connect_ex(('203.0.113.1', 9)) != 0
s.close()
print('live-python-isolation-ok')
"""
    result = code_sandbox.code_sandbox(code, language="python", timeout=10, approval_cb=lambda *_: True)
    assert "Verified OK (exit=0)" in result, result
    assert "live-python-isolation-ok" in result


def test_live_bwrap_bash_execution(live_bwrap):
    """Real bash subprocess executes inside the bwrap command built by Celina."""
    result = code_sandbox.code_sandbox("printf live-bash-ok", language="bash", timeout=10,
                                       approval_cb=lambda *_: True)
    assert "Verified OK (exit=0)" in result, result
    assert "live-bash-ok" in result

if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
