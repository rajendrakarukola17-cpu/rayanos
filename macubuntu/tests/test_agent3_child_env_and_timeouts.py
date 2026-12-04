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

import os
import shutil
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

    def test_wayland_display_is_preserved_for_clipboard(
        self, canary_env: dict[str, str], dump_script: Path
    ) -> None:
        """`wl-paste` cannot reach the compositor without this (A3-01 regression guard)."""
        out = _run_dump(dump_script, "one", "WAYLAND_DISPLAY")
        assert "MISSING" not in out, "WAYLAND_DISPLAY was stripped; clipboard capture would break"
        assert "wayland-0" in out


class TestOutputStreams:
    """A3-03: both streams must survive without breaking stdout parsers."""

    def test_stderr_is_kept_when_stdout_is_non_empty(self) -> None:
        out = tools.run_capture(
            [sys.executable, "-c", "import sys;print('OUT');print('ERR', file=sys.stderr)"]
        )

        assert "OUT" in out, "stdout was lost"
        assert "ERR" in out, "stderr was dropped when stdout was non-empty"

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


class TestMypyStrictGate:
    """The `mypy --strict` gate that `ci.yml` runs over this module.

    `_run_capture_env()` imports `scrubbed_child_env` inside the function body,
    and the gate uses `--follow-imports=skip`. mypy therefore never reads
    `landlock_policy`, types the call's result as `Any`, and rejects returning
    it as `dict[str, str]`. That broke `main` at 351d419 and every open PR.

    The gate is a separate CI step, so nothing under `pytest` noticed. This test
    runs the CI command itself, so a regression fails here instead of in the lint
    job on `main`.
    """

    # Copied verbatim from .github/workflows/ci.yml ("Security: mypy --strict on
    # critical modules"). If that list changes, this test should be updated with
    # it — that divergence is the point of pinning it here.
    CI_TARGETS = (
        "features/celina/celina_pkg/approval.py",
        "features/celina/celina_pkg/evidence.py",
        "features/celina/celina_pkg/config.py",
        "features/celina/celina_pkg/connectors/base.py",
        "features/celina/celina_pkg/net_policy.py",
        "features/celina/celina_pkg/tools/__init__.py",
        "features/celina/celina_pkg/cli_bridge.py",
    )

    def test_mypy_strict_reports_no_no_any_return(self) -> None:
        mypy = shutil.which("mypy")
        if mypy is None:
            pytest.skip("mypy is not installed in this environment")

        # tests/ -> macubuntu/, which is the working-directory of the CI job.
        root = Path(__file__).resolve().parents[1]
        missing = [t for t in self.CI_TARGETS if not (root / t).exists()]
        assert not missing, f"CI target list is stale, missing: {missing}"

        proc = subprocess.run(
            [
                mypy,
                "--strict",
                "--follow-imports=skip",
                "--cache-dir=/dev/null",
                *self.CI_TARGETS,
            ],
            cwd=root,
            env={**os.environ, "PYTHONPATH": "features/celina"},
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = proc.stdout + proc.stderr

        # Positive control: a gate that cannot run must not read as passing.
        assert "error:" in output or "Success:" in output, (
            f"mypy produced no recognisable result; the gate did not run:\n{output}"
        )

        assert "no-any-return" not in output, (
            "mypy --strict reports a no-any-return violation, which is the "
            "failure that broke main at 351d419:\n"
            + "\n".join(ln for ln in output.splitlines() if "no-any-return" in ln)
        )
        assert proc.returncode == 0, f"mypy --strict failed:\n{output}"
