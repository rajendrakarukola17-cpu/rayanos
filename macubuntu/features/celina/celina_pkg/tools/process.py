"""Process and subprocess execution tools (extracted from tools/__init__.py).

Provides `run_capture`, `launch_detached`, `send_notification`, and the
broker-executor seam functions. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

import os
import shutil
import subprocess

from celina_pkg import config


def _run_capture_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal allowlisted environment for a `run_capture` child.

    `extra_env` is the caller's reviewed addition — for example the clipboard
    call sites pass `{"WAYLAND_DISPLAY": ...}`. Keys are restricted to the
    caller's own explicit request; there is no global widening.

    The `dict(...)` wrapper is not redundant. The `mypy --strict` gate in
    `.github/workflows/ci.yml` runs with `--follow-imports=skip`, so it never
    reads `landlock_policy` and types this call's result as `Any`; returning that
    directly is a `no-any-return` violation (the breakage on `main` at 351d419,
    fixed in #128). Building the dict makes the declared return type hold under
    that flag without a `# type: ignore`, and keeps the import lazy.
    """
    from celina_pkg.landlock_policy import scrubbed_child_env

    return dict(scrubbed_child_env(extra=dict(extra_env) if extra_env else None))


def _clipboard_child_env() -> dict[str, str]:
    """Extra environment a `wl-paste` child needs, and nothing more.

    `wl-paste` resolves the compositor socket as
    $XDG_RUNTIME_DIR/$WAYLAND_DISPLAY. XDG_RUNTIME_DIR already survives the
    shared scrubber; WAYLAND_DISPLAY does not, so the clipboard call sites —
    and only they — request it.
    """
    display = os.environ.get("WAYLAND_DISPLAY")
    return {"WAYLAND_DISPLAY": display} if display else {}


def run_capture(
    cmd: list[str], timeout: int = 5, *, extra_env: dict[str, str] | None = None
) -> str:
    """Safely executes an allowlisted command without shell=True.

    The child receives a scrubbed environment: ambient API keys, tokens and
    loader-injection variables (LD_PRELOAD, PYTHONPATH, ...) never reach it.
    `extra_env` is the only way to add anything, and only for the variables
    that specific call site needs (the clipboard sites request
    WAYLAND_DISPLAY). See `_run_capture_env`.

    Output contract (W-2): **stdout is the result; stderr is appended only when
    the command failed** (``returncode != 0`` or the run raised).

    Why not always append: two callers treat the returned text as a
    line-oriented list of file paths — ``find_files`` (fd) and
    ``grep_in_files`` (rg) both do ``for line in out.splitlines()``. A
    successful command that warns on stderr (rg on an unreadable subdirectory
    is the classic case) would inject a sentence where a path is expected, and
    that line would be reported to the user as a matching file. Suppressing it
    costs nothing, because a successful command's stderr is by definition not
    a failure reason.

    Why still append on failure: that stderr IS the reason, and dropping it was
    the original A3-03 defect — a failed command reported only its partial
    stdout. ``rg`` exiting 2 with matches on stdout and a permission error on
    stderr must surface both, so the user can tell "no matches" from "could not
    search everything".
    """
    if not cmd or not shutil.which(cmd[0]):
        return f"Error: Required utility '{cmd[0]}' not found."
    try:
        res = subprocess.run(  # noqa: S603  # shell=False; cmd[0] validated via shutil.which before execution
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_run_capture_env(extra_env),
        )
    except subprocess.TimeoutExpired:
        return "Error: Command timed out."
    except Exception as exc:
        return f"Error: {exc}"

    stdout = (res.stdout or "").strip()
    stderr = (res.stderr or "").strip()
    error = getattr(res, "error", None)
    error = str(error).strip() if error else ""

    failed = getattr(res, "returncode", 0) != 0
    if not failed:
        # Success: stdout is the answer. See the output contract above for why
        # a successful command's stderr is deliberately not appended.
        return stdout

    # Failure: stdout may hold partial results worth keeping, and stderr holds
    # the reason. Both are returned, stdout first to preserve the old ordering.
    parts = [p for p in (stdout, error, stderr) if p]
    return "\n".join(parts)


def _broker_owned_system_executor_available() -> bool:
    """No authenticated broker-owned system executor is wired here."""
    return False


def _system_executor_denied() -> str:
    return "Denied: trusted broker-owned system executor is unavailable."


def launch_detached(cmd: list[str]) -> bool:
    """Launch only when a broker-owned executor is available."""
    if not _broker_owned_system_executor_available():
        return False
    if not cmd or not shutil.which(cmd[0]):
        return False
    try:
        subprocess.Popen(  # noqa: S603  # shell=False; cmd[0] validated via shutil.which before execution
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def send_notification(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        launch_detached(["notify-send", "-a", config.get_assistant_name(), title, body])
