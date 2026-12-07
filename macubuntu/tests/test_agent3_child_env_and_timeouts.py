"""A3-01 / A3-03 / A3-05 — child-process environment, output, and timeout.

Three defects in `celina_pkg.tools`:

* A3-01 — `run_capture()` passes no ``env=``, so every child inherits the
  parent's whole environment, including cloud API keys and the approval
  issuer key.
* A3-03 — `run_capture()` returns ``stdout or error or stderr``, so stderr is
  silently discarded whenever stdout is non-empty, and a command that fails
  with a message on stderr and noise on stdout reports the noise.
* A3-05 — the ``gnome-screenshot`` fallback in ``visual_intelligence`` runs
  with no ``timeout=``, so a wedged compositor hangs the caller forever.

These tests deliberately assert on **observable child process behaviour**
(a child that reports its own environment / writes to both streams), not on
the implementation's internals, so they cannot pass by mocking the very thing
under test.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from celina_pkg import tools


# Secrets that must never reach a child. Named after the categories the audit
# called out; each is given a distinctive value so a leak is unambiguous.
_SECRETS = {
    "AWS_SECRET_ACCESS_KEY": "aws-canary-value",
    "AWS_ACCESS_KEY_ID": "aws-id-canary",
    "OPENAI_API_KEY": "sk-canary-value",
    "ANTHROPIC_API_KEY": "ant-canary-value",
    "GITHUB_TOKEN": "ghp-canary-value",
    "CELINA_APPROVAL_ISSUER_KEY": "feedface-cafebabe",
    "LD_PRELOAD": "/tmp/evil.so",
    "LD_LIBRARY_PATH": "/tmp/evil-lib",
    "PYTHONPATH": "/tmp/evil-python",
}

# Values that ARE legitimate for a child: locale, path discovery, and the
# display/session variables the clipboard helper genuinely needs.
_EXPECTED_KEPT = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": "/home/testuser",
    "LANG": "en_GB.UTF-8",
    "XDG_RUNTIME_DIR": "/run/user/1000",
    "WAYLAND_DISPLAY": "wayland-0",
}



# A real script on disk: passing multi-line code through `python -c` on a
# command line is fragile, and a broken script exits non-zero with a
# SyntaxError that would make a "secret not leaked" assertion pass vacuously.
_DUMP_ENV_SCRIPT = """\
import os, sys
mode = sys.argv[1]
if mode == "names":
    print("\\n".join(os.environ))
elif mode == "values":
    print("\\n".join(f"{k}={v}" for k, v in os.environ.items()))
elif mode == "one":
    print(os.environ.get(sys.argv[2], "MISSING"))
"""


@pytest.fixture
def dump_script(tmp_path: Path) -> Path:
    path = tmp_path / "dump_env.py"
    path.write_text(_DUMP_ENV_SCRIPT)
    return path


def _run_dump(script: Path, mode: str, arg: str | None = None) -> str:
    cmd = [sys.executable, str(script), mode]
    if arg is not None:
        cmd.append(arg)
    return tools.run_capture(cmd)


@pytest.fixture
def canary_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Put every secret and every legitimate variable into the parent env."""
    for key, value in {**_SECRETS, **_EXPECTED_KEPT}.items():
        monkeypatch.setenv(key, value)
    return {**_SECRETS, **_EXPECTED_KEPT}


class TestChildEnvScrubbing:
    """A3-01: ambient secrets must not reach a child; needed vars must."""

    def test_child_actually_runs(self, canary_env: dict[str, str], dump_script: Path) -> None:
        """Guard against a vacuous pass: a broken child must not look like no-leak."""
        out = _run_dump(dump_script, "one", "HOME")
        assert "testuser" in out, f"the child did not run as expected: {out!r}"
        assert "Traceback" not in out and "SyntaxError" not in out

    def test_ambient_secrets_do_not_reach_the_child(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        out = _run_dump(dump_script, "names")
        assert "testuser" in _run_dump(dump_script, "one", "HOME"), "child did not run"

        keystream = out.splitlines()
        for key in _SECRETS:
            assert key not in keystream, f"{key} leaked into the child environment"

    def test_secret_values_never_appear_in_output(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        out = _run_dump(dump_script, "values")
        assert "testuser" in out, "child did not run"

        for key, value in _SECRETS.items():
            assert value not in out, f"value of {key} appeared in child output"

    def test_locale_and_path_are_preserved(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        out = _run_dump(dump_script, "one", "LANG")
        assert "en_GB.UTF-8" in out, "LANG was stripped; locale-dependent output would break"

    # ----- W-1: WAYLAND_DISPLAY is scoped to the clipboard call sites only -----
    #
    # `wl-paste` needs it to find the compositor socket. Nothing else does, so
    # granting it module-wide gave every child (ps, rg, fd, uptime, free) a
    # display handle it has no use for. These two tests pin the scope in both
    # directions: present where required, absent everywhere else.

    def test_wayland_display_is_present_for_clipboard_children(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        """The clipboard call sites must still work: no var, no compositor."""
        out = tools.run_capture(
            [sys.executable, str(dump_script), "one", "WAYLAND_DISPLAY"],
            extra_env={"WAYLAND_DISPLAY": "wayland-0"},
        )
        assert "MISSING" not in out, "WAYLAND_DISPLAY was stripped from a clipboard child"
        assert "wayland-0" in out

    def test_wayland_display_is_absent_for_non_display_children(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        """ps / rg / fd have no business seeing a display handle (W-1)."""
        out = _run_dump(dump_script, "one", "WAYLAND_DISPLAY")
        assert "MISSING" in out, (
            "WAYLAND_DISPLAY reached a non-display child; it must be scoped to the "
            "clipboard call sites via extra_env"
        )

    def test_wayland_display_scope_covers_both_clipboard_call_sites(self) -> None:
        """Both `wl-paste` call sites (get_clipboard, get_highlighted_text) opt in.

        Asserted against the module source so a future edit cannot silently drop
        one of them: the clipboard simply stops working if it does.
        """
        import ast
        import inspect
        import textwrap

        # Since the tools monolith split, the clipboard functions live in
        # celina_pkg.tools.clipboard; scan that module's source.
        import sys as _sys

        _clipboard_mod = _sys.modules["celina_pkg.tools.clipboard"]
        tree = ast.parse(textwrap.dedent(inspect.getsource(_clipboard_mod)))
        wanted = {"get_clipboard", "get_highlighted_text"}
        found: dict[str, bool] = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                body = ast.get_source_segment(
                    textwrap.dedent(inspect.getsource(_clipboard_mod)), node
                ) or ""
                calls = [
                    c
                    for c in ast.walk(node)
                    if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name)
                    and c.func.id == "run_capture"
                ]
                found[node.name] = any(
                    kw.arg == "extra_env" for c in calls for kw in c.keywords
                )

        assert set(found) == wanted, f"clipboard functions not found: {sorted(found)}"
        for name, ok in found.items():
            assert ok, f"{name} does not pass extra_env to its wl-paste child"


class TestOutputStreams:
    """A3-03: both streams must survive without breaking stdout parsers."""

    def test_failing_command_keeps_stderr_when_stdout_is_non_empty(self) -> None:
        """A3-03, narrowed by W-2: stderr survives when the command FAILED.

        The original A3-03 defect was that stderr was discarded *always*,
        including failures. W-2 keeps the failure half and drops the success
        half (see TestStderrContract), so this asserts the half that matters.
        """
        out = tools.run_capture(
            [
                sys.executable,
                "-c",
                "import sys;print('OUT');print('ERR', file=sys.stderr);sys.exit(1)",
            ]
        )

        assert "OUT" in out, "stdout was lost"
        assert "ERR" in out, "stderr was dropped on a failing command"

    def test_stdout_only_output_is_unchanged(self) -> None:
        """Callers parse stdout (e.g. `ps`, `uptime`); no stderr must mean no noise."""
        out = tools.run_capture([sys.executable, "-c", "print('only-stdout')"])

        assert out == "only-stdout", f"stdout-only output changed shape: {out!r}"

    def test_empty_stderr_does_not_append_blank_lines(self) -> None:
        out = tools.run_capture([sys.executable, "-c", "print('value')"])

        assert out == "value", f"trailing/leading whitespace leaked in: {out!r}"

    def test_failing_command_reports_its_stderr(self) -> None:
        """A non-zero exit with a message must surface the message, not silence."""
        out = tools.run_capture(
            [sys.executable, "-c", "import sys;print('partial');print('boom', file=sys.stderr);sys.exit(3)"]
        )

        assert "boom" in out, f"failure reason lost: {out!r}"


class TestScreenshotTimeout:
    """A3-05: the screenshot fallback must not hang the caller forever."""

    def test_gnome_screenshot_is_invoked_with_a_timeout(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Assert the *timeout argument* is passed, and expiry is handled."""
        captured: dict[str, object] = {}

        def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            raise subprocess.TimeoutExpired(cmd="gnome-screenshot", timeout=1)

        import celina_pkg.tools.visual_intelligence as vi

        monkeypatch.setattr(vi.subprocess, "run", fake_run)

        # The caller must not propagate TimeoutExpired; it must fail closed with
        # a clear message.
        with pytest.raises(RuntimeError) as excinfo:
            vi._capture_via_gnome_screenshot(base_dir=tmp_path / "shots")

        kwargs = captured["kwargs"]
        assert isinstance(kwargs, dict)
        assert "timeout" in kwargs, "gnome-screenshot was invoked without a timeout"
        assert isinstance(kwargs["timeout"], (int, float))
        assert "timed out" in str(excinfo.value).lower() or "timeout" in str(excinfo.value).lower(), (
            f"expiry was not surfaced clearly: {excinfo.value}"
        )

class TestStderrContract:
    """W-2: stderr is appended only when the command FAILED.

    Rationale: two callers treat `run_capture` output as a line-oriented list of
    file paths (`find_files` via fd, and `grep_in_files` via rg). Appending a
    successful command's warnings puts a non-path line into that list. Only a
    failing command's stderr explains a failure, so only that is appended.
    """

    def test_successful_command_with_warnings_appends_no_stderr(self) -> None:
        """exit 0 + warnings on stderr -> stdout only (the rg-on-success case)."""
        out = tools.run_capture(
            [
                sys.executable,
                "-c",
                "import sys;print('RESULT');print('WARNING: noisy', file=sys.stderr)",
            ]
        )
        assert out == "RESULT", f"stderr polluted a successful command's output: {out!r}"

    def test_failing_command_appends_its_stderr(self) -> None:
        """exit 2 + partial stdout -> both, so the reason is visible."""
        out = tools.run_capture(
            [
                sys.executable,
                "-c",
                "import sys;print('PARTIAL');print('boom: a real error', file=sys.stderr);sys.exit(2)",
            ]
        )
        assert "PARTIAL" in out, f"partial stdout was lost: {out!r}"
        assert "boom: a real error" in out, f"failure reason was lost: {out!r}"

    def test_successful_command_output_is_byte_identical(self) -> None:
        """No stderr at all: output must be exactly stdout, stripped (unchanged)."""
        out = tools.run_capture([sys.executable, "-c", "print('value')"])
        assert out == "value"

    def test_rg_style_exit_2_with_partial_stdout_is_reported(self) -> None:
        """rg exits 2 on an unreadable path but still printed matches to stdout.

        Modelled exactly: matches on stdout, the error on stderr, exit code 2.
        Both must survive, because dropping either loses information the user
        needs to tell "no matches" from "could not search everywhere".
        """
        out = tools.run_capture(
            [
                sys.executable,
                "-c",
                (
                    "import sys;"
                    "print('file.py:12:match');"
                    "print('permission denied: /root/x', file=sys.stderr);"
                    "sys.exit(2)"
                ),
            ]
        )
        assert "file.py:12:match" in out
        assert "permission denied" in out


class TestRunCaptureEnvMypyRegression:
    """Regression for PR #129: mypy --strict (CI set, --follow-imports=skip)
    failed on _run_capture_env returning the Any-typed scrubbed_child_env()
    result directly (no-any-return). The fix must keep the declared
    dict[str, str] return honest: either an annotated binding or an explicit
    dict(...) construction -- never the bare call."""

    def test_run_capture_env_returns_str_dict_at_runtime(self):
        env = tools._run_capture_env()
        assert isinstance(env, dict)
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())

    def test_run_capture_env_source_never_returns_bare_any_call(self):
        import ast
        import inspect

        tree = ast.parse(inspect.getsource(tools._run_capture_env))
        for node in ast.walk(tree):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
                func = node.value.func
                name = getattr(func, "id", None) or getattr(func, "attr", None)
                assert name != "scrubbed_child_env", (
                    "returning scrubbed_child_env(...) directly reintroduces "
                    "the mypy --strict no-any-return failure fixed in PR #129"
                )
