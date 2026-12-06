"""Celina AI (Celly) - Structured Subprocess Runner (Phase 2)
Eliminates false-success string parsing by returning a structured CommandResult
with returncode, stdout, stderr, and timeout status for every OS invocation.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    command: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def output(self) -> str:
        return (self.stdout or self.stderr).strip()


def build_child_env(env: Mapping[str, str] | None = None) -> dict[str, str] | None:
    """Build the environment for a child process, including the RY-06 request id.

    A child process is a separate address space: it cannot read the parent's
    `ContextVar`, so the only way to correlate it is an environment variable.
    Doing that here -- the one helper every non-trivial spawn goes through --
    means callers do not each have to remember.

    Returns `None` when there is neither a request id nor an explicit env, so
    the child inherits the parent environment exactly as before. That matters:
    `env={...}` *replaces* rather than extends, so returning a near-empty dict
    would strip PATH and break every command.
    """
    request_id = ""
    try:
        from . import events

        request_id = events.current_request_id() or ""
    except Exception:  # noqa: BLE001 - correlation must never break a command
        request_id = ""

    if env is None and not request_id:
        return None
    child = dict(os.environ) if env is None else dict(env)
    if request_id:
        child["CELINA_REQUEST_ID"] = request_id
    return child


def run_command(
    cmd: Sequence[str],
    *,
    timeout: float = 5.0,
    env: Mapping[str, str] | None = None,
    cwd: str | None = None,
) -> CommandResult:
    """Safely executes a command list without shell=True and returns CommandResult.

    The child receives `CELINA_REQUEST_ID` when a request id is bound, so the
    work it does is attributable to the request that caused it.
    """
    cmd_list = [str(c) for c in cmd]
    if not cmd_list:
        return CommandResult(returncode=2, stdout="", stderr="Empty command.", command=())
    try:
        proc = subprocess.run(
            cmd_list,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=build_child_env(env),
            cwd=cwd,
        )
        return CommandResult(
            returncode=int(proc.returncode),
            stdout=(proc.stdout or "").strip(),
            stderr=(proc.stderr or "").strip(),
            timed_out=False,
            command=tuple(cmd_list),
        )
    except subprocess.TimeoutExpired as exc:
        out_s = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        err_s = (
            exc.stderr.decode("utf-8", errors="replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        return CommandResult(
            returncode=124,
            stdout=out_s.strip(),
            stderr=(err_s or f"Command timed out after {timeout}s.").strip(),
            timed_out=True,
            command=tuple(cmd_list),
        )
    except OSError as exc:
        return CommandResult(
            returncode=126,
            stdout="",
            stderr=str(exc),
            timed_out=False,
            command=tuple(cmd_list),
        )
