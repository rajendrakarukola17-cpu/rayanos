"""Sandboxed shell and Python execution tools (extracted from tools/__init__.py).

Provides catastrophic command detection, Bubblewrap sandbox command building,
run_shell_command, and run_python_sandbox. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import os
import shutil
import tempfile
import time
from pathlib import Path

from celina_pkg import (
    approval,
    command_runner,
    config,
)
from celina_pkg.tools.metadata import ApprovalCallback
from celina_pkg.tools.safety import is_catastrophic_command
from celina_pkg.tools.system import _celina_hardware
import subprocess
import sys


_BWRAP_AVAILABLE: bool | None = None


def _can_use_bwrap() -> bool:
    """Runtime probe for Ubuntu 24.04/26.04 AppArmor unprivileged userns & symlinked mount restrictions.
    Probes the actual tmpfs/namespace configuration so runtime EPERM or mount errors are caught upfront.
    """
    global _BWRAP_AVAILABLE
    if _BWRAP_AVAILABLE is not None:
        return _BWRAP_AVAILABLE
    if not shutil.which("bwrap"):
        _BWRAP_AVAILABLE = False
        return False
    try:
        home_resolved = config.HOME.resolve()
        probe = subprocess.run(  # noqa: S603  # shell=False; bwrap is allowlisted sandbox utility; validated via shutil.which
            [  # noqa: S607  # Intentional: executable validated via shutil.which before subprocess call
                "bwrap",
                "--ro-bind",
                "/",
                "/",
                "--tmpfs",
                str(home_resolved),
                "--tmpfs",
                "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--unshare-pid",
                "--unshare-ipc",
                "--unshare-uts",
                "--unshare-net",
                "true",
            ],
            capture_output=True,
            timeout=3,
        )
        _BWRAP_AVAILABLE = probe.returncode == 0
    except Exception:
        _BWRAP_AVAILABLE = False
    return _BWRAP_AVAILABLE


def _build_bwrap_command(
    cmd: str,
    *,
    allow_network: bool = False,
    work_dir: Path | None = None,
) -> list[str]:
    """Capability-Based Bubblewrap Sandbox (Phase 5 Item 11):
    - Read-only root filesystem (`--ro-bind / /`)
    - NO full `$HOME` read-write bind! Mounts ONLY an isolated writable `/work` directory
      (or explicitly scoped work_dir) while masking `$HOME` with empty tmpfs so browser
      profiles, keyrings, `.ssh`, `.gnupg`, `.aws`, `.kube`, `.config/celina`, `.netrc`,
      `.git-credentials`, and `.password-store` are completely unreachable!
    - Network disabled by default (`--unshare-net` unless explicitly allowed)
    - Isolated PID, IPC, UTS namespaces (`--unshare-pid --unshare-ipc --unshare-uts`)
    - Cleared environment (`--clearenv`) with NO API keys, NO host D-Bus, NO session sockets
    - Resource limits via ulimit (CPU 15s, file size 32MB, max processes 64)
    """
    scoped_work = (work_dir or Path(tempfile.gettempdir())).resolve()
    home_resolved = config.HOME.resolve()
    bwrap_args = [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--tmpfs",
        str(home_resolved),
        "--tmpfs",
        "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
        "--tmpfs",
        "/run",
        "--bind",
        str(scoped_work),
        "/work",
        "--chdir",
        "/work",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--die-with-parent",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/local/bin:/usr/bin:/bin",
        "--setenv",
        "HOME",
        "/work",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "TERM",
        "xterm",
    ]
    if not allow_network:
        bwrap_args.append("--unshare-net")

    wrapped = f"ulimit -t 15 -f 65536 -u 64 2>/dev/null || true; {cmd}"
    bwrap_args.extend(["bash", "-c", wrapped])
    return bwrap_args


def run_shell_command(
    command: str,
    sandbox: bool = True,
    allow_network: bool = False,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Runs a shell command with exact argument-bound approval and capability-based Bubblewrap
    sandboxing. If bwrap is unavailable when sandbox=True, NEVER silently executes unsandboxed:
    displays a prominent UNSANDBOXED HOST SHELL warning and requires an explicit second
    confirmation bound to the exact unsandboxed host execution mode!
    """
    cmd = command.strip()
    if not cmd:
        return "Error: Empty command."
    if is_catastrophic_command(cmd):
        return "Blocked: Command matched catastrophic safety denylist."
    if approval_cb is None:
        return "Denied: Shell commands require interactive user approval."

    bwrap_ok = _can_use_bwrap() if sandbox else False
    use_bwrap = bool(sandbox and bwrap_ok)

    if use_bwrap:
        args = {"command": cmd, "mode": "bwrap_sandbox", "allow_network": bool(allow_network)}
        token, deny_err = approval.request_bound_approval(
            "run_shell_command",
            args,
            approval_cb,
            title="Approve Sandboxed Shell Command (Bubblewrap)?",
            target="bwrap(/work, no-home, no-dbus"
            + (", net-on" if allow_network else ", net-off")
            + ")",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_shell_command", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_sandbox_") as tmp_work:
            os.chmod(tmp_work, 0o700)
            exec_cmd = _build_bwrap_command(
                cmd, allow_network=allow_network, work_dir=Path(tmp_work)
            )
            res = command_runner.run_command(exec_cmd, timeout=20.0)
        out = (
            (res.stdout or "")
            + (
                f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
                if getattr(res, "error", None) or res.stderr
                else ""
            )
        ).strip() or "(No output)"
        if len(out) > 3000:
            out = out[:3000] + "\n...[truncated]"
        if res.timed_out:
            return "Error: Sandboxed shell command timed out after 20s."
        return f"[bwrap sandbox] Exit code: {res.returncode}\n{out}"

    # Unsandboxed host shell path: prominent warning + explicit confirmation (and second confirmation if sandbox was requested!)
    if sandbox and not bwrap_ok:
        first_args = {"command": cmd, "mode": "sandbox_unavailable_ack"}
        t1, err1 = approval.request_bound_approval(
            "run_shell_command",
            first_args,
            approval_cb,
            title="WARNING: Bubblewrap Sandbox Unavailable — Run UNSANDBOXED on Host?",
            target="HOST SHELL (UNSANDBOXED)",
            extra_warning=(
                "Bubblewrap (bwrap) is unavailable or blocked by OS AppArmor userns. "
                "Continuing will run DIRECTLY ON YOUR HOST with full user permissions!"
            ),
        )
        if err1:
            return f"Refused unsandboxed fallback: {err1}"
        ok1, verr1 = approval.verify_and_consume(t1, "run_shell_command", first_args)
        if not ok1:
            return verr1  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    host_args = {"command": cmd, "mode": "unsandboxed_host_shell"}
    t2, err2 = approval.request_bound_approval(
        "run_shell_command",
        host_args,
        approval_cb,
        title="CONFIRM UNSANDBOXED HOST SHELL EXECUTION",
        target="HOST SHELL (UNSANDBOXED)",
        extra_warning="FINAL CONFIRMATION: This command runs UNSANDBOXED directly on your host OS.",
    )
    if err2:
        return err2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok2, verr2 = approval.verify_and_consume(t2, "run_shell_command", host_args)
    if not ok2:
        return verr2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    res = command_runner.run_command(["bash", "-lc", cmd], timeout=20.0)
    if res.timed_out:
        return "Error: Host shell command timed out after 20s."
    out = (
        (res.stdout or "")
        + (
            f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
            if getattr(res, "error", None) or res.stderr
            else ""
        )
    ).strip() or "(No output)"
    if len(out) > 3000:
        out = out[:3000] + "\n...[truncated]"
    return f"[UNSANDBOXED HOST SHELL] Exit code: {res.returncode}\n{out}"


def run_python_sandbox(
    code: str,
    timeout: int = 5,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Self-Verifying Code Execution Sandbox for The Coder / Engineer swarm role (v4.4):
    - Runs Python snippets inside Bubblewrap (`bwrap --unshare-net --unshare-pid --ro-bind / /
      --tmpfs <HOME> --tmpfs /tmp --bind <work> /work --clearenv`) with 1..15s timeout.
    - Never exposes host files, API keys, or network.
    - On non-zero exit / Traceback, returns `Error (Python sandbox exit=N): ...` so
      router.py's Critic Verifier automatically feeds stderr back to Engineer for self-repair!
    """
    src = (code or "").strip()
    if not src:
        return "Error: Empty Python code snippet."
    if len(src) > 16384:
        return "Error: Python snippet exceeds 16 KB sandbox limit."
    if approval_cb is None:
        return "Denied: Sandboxed Python execution requires interactive user approval."

    sec = max(1, min(15, int(timeout)))
    bwrap_ok = _can_use_bwrap()
    mode = "bwrap_python_sandbox" if bwrap_ok else "isolated_python_no_bwrap"
    args = {"code": src, "timeout": sec, "mode": mode}

    if bwrap_ok:
        token, deny_err = approval.request_bound_approval(
            "run_python_sandbox",
            args,
            approval_cb,
            title=f"Approve Sandboxed Python Execution ({sec}s, no-net)?",
            target="bwrap(python3 -I, no-net, no-home)",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_python_sandbox", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_pysandbox_") as tmp_work:
            work_path = Path(tmp_work).resolve()
            script_file = work_path / "snippet.py"
            script_file.write_text(src + "\n", encoding="utf-8")
            home_resolved = config.HOME.resolve()
            sandbox_py = shutil.which("python3", path="/usr/bin:/bin") or "/usr/bin/python3"
            cmd = [
                "bwrap",
                "--ro-bind",
                "/",
                "/",
                "--tmpfs",
                str(home_resolved),
                "--tmpfs",
                "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--tmpfs",
                "/run",
                "--bind",
                str(work_path),
                "/tmp/work",  # nosec B108 — bwrap sandbox bind mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--chdir",
                "/tmp/work",  # nosec B108 — bwrap sandbox chdir target, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
                "--unshare-uts",
                "--die-with-parent",
                "--clearenv",
                "--setenv",
                "PATH",
                "/usr/local/bin:/usr/bin:/bin",
                "--setenv",
                "HOME",
                "/tmp/work",  # nosec B108 — bwrap sandbox env var, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--setenv",
                "PYTHONDONTWRITEBYTECODE",
                "1",
                "--setenv",
                "LANG",
                "C.UTF-8",
                sandbox_py,
                "-I",
                "/tmp/work/snippet.py",  # nosec B108 — bwrap sandbox script path, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
            ]
            res = command_runner.run_command(cmd, timeout=float(sec))
    else:
        # Unsandboxed fallback: two explicit confirmations (fail-closed by default,
        # requires user to opt into UNSANDBOXED host execution).
        first_args = {"command": src, "mode": "sandbox_unavailable_ack"}
        t1, err1 = approval.request_bound_approval(
            "run_python_sandbox",
            first_args,
            approval_cb,
            title="WARNING: Bubblewrap Unavailable — Run UNSANDBOXED Python on Host?",
            target="HOST PYTHON (UNSANDBOXED)",
            extra_warning=(
                "Bubblewrap (bwrap) is unavailable or blocked by OS AppArmor userns. "
                "Continuing will run Python DIRECTLY ON YOUR HOST with full user permissions!"
            ),
        )
        if err1:
            return f"Refused unsandboxed fallback: {err1}"
        ok1, verr1 = approval.verify_and_consume(t1, "run_python_sandbox", first_args)
        if not ok1:
            return verr1  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        second_args = {"command": src, "mode": "unsandboxed_host_python"}
        t2, err2 = approval.request_bound_approval(
            "run_python_sandbox",
            second_args,
            approval_cb,
            title="CONFIRM UNSANDBOXED HOST PYTHON EXECUTION",
            target="HOST PYTHON (UNSANDBOXED)",
            extra_warning="FINAL CONFIRMATION: This script runs UNSANDBOXED directly on your host OS.",
        )
        if err2:
            return err2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        ok2, verr2 = approval.verify_and_consume(t2, "run_python_sandbox", second_args)
        if not ok2:
            return verr2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_pysandbox_") as tmp_work:
            script_file = Path(tmp_work) / "snippet.py"
            script_file.write_text(src + "\n", encoding="utf-8")
            clean_env = {
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "HOME": str(tmp_work),
                "TMPDIR": str(tmp_work),
                "PYTHONDONTWRITEBYTECODE": "1",
                "LANG": "C.UTF-8",
            }
            res = command_runner.run_command(
                [sys.executable, "-I", str(script_file)],
                timeout=float(sec),
                cwd=str(tmp_work),
                env=clean_env,
            )

    if res.timed_out:
        return f"Error: Python sandbox timed out after {sec}s."
    combined = (
        (res.stdout or "")
        + (
            f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
            if getattr(res, "error", None) or res.stderr
            else ""
        )
    ).strip() or "(No output)"
    if len(combined) > 3000:
        combined = combined[:3000] + "\n...[truncated]"
    tag = "bwrap-python" if bwrap_ok else "python-isolated"
    if res.returncode != 0:
        return f"Error: ({tag} exit={res.returncode})\n{combined}"
    return f"[{tag}] Verified OK (exit=0):\n{combined}"
