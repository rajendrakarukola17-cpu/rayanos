"""Issue #38: install.sh must reject malformed input instead of accepting it.

Three reported defects, one shape: a value that cannot mean anything is accepted
and either silently replaced or silently ignored.

1. `--profile ''`      -> the validator is guarded by `[[ -n "$PROFILE" ]]`, so an
                          empty value skips validation and falls back to
                          default-8gb.
2. `--name`/`--nickname`/`TARGET_USER` with shell metacharacters -> accepted, and
                          the value reaches paths, unit template instances and
                          rendered configs as interpolated text.
3. `--only 999`        -> matches no stage, prints a warning, and exits **0**.

These tests drive the real script in --dry-run. They assert exit codes and, for
the injection cases, that no attacker-controlled command ran.
"""

import os
import subprocess
from pathlib import Path

import pytest

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
INSTALL_SH = MACUBUNTU_DIR / "install.sh"


# A "valid input is accepted" assertion is a property of the CODE, so it must not
# be decided by the host's own OS/RAM. This sandbox is Ubuntu 12 / 4 GB, where the
# preflight gates correctly refuse; CI is Ubuntu 24.04 / 16 GB, where they pass.
# Overriding exactly the three gates that differ makes both runs agree, and the
# override itself is exercised and asserted loud by test_preflight_gates.py.
ACCEPT_ENV = {"MACUBUNTU_SKIP_GATES": "OS RAM DISK"}


def _run(args, extra_env=None, home=None, accept=False):
    env = os.environ.copy()
    env.update(
        {
            "http_proxy": "http://127.0.0.1:1",
            "https_proxy": "http://127.0.0.1:1",
        }
    )
    if accept:
        env.update(ACCEPT_ENV)
    if home is not None:
        env.update(
            {
                "HOME": str(home),
                "TARGET_HOME": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_HOME": str(home / ".local" / "share"),
                "XDG_STATE_HOME": str(home / ".local" / "state"),
            }
        )
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", str(INSTALL_SH), "--dry-run", *args],
        cwd=str(MACUBUNTU_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


@pytest.fixture()
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


# ---------------------------------------------------------------------------
# 1. Empty --profile must not fall back to a default
# ---------------------------------------------------------------------------


def test_empty_profile_is_rejected(home):
    p = _run(["--profile", ""], home=home)
    assert p.returncode == 2, f"expected 2, got {p.returncode}: {p.stdout[-300:]}"
    combined = p.stdout + p.stderr
    assert "profile" in combined.lower()


def test_empty_profile_does_not_report_a_fallback_profile(home):
    """The old behaviour printed `Profile: default-8gb`, i.e. it lied about input."""
    p = _run(["--profile", ""], home=home)
    assert "Profile:  default-8gb" not in p.stdout


def test_whitespace_profile_is_rejected(home):
    p = _run(["--profile", "   "], home=home)
    assert p.returncode == 2


def test_unknown_profile_still_rejected(home):
    """Regression guard: the pre-existing validator must keep working."""
    p = _run(["--profile", "nope"], home=home)
    assert p.returncode == 2


@pytest.mark.parametrize("profile", ["default-8gb", "macos-only", "power-user"])
def test_valid_profile_passes_validation(home, profile):
    """A known profile must clear *arg* validation, which is a property of the code.

    Only macos-only can complete on every host: default-8gb and power-user
    install Celina, and this sandbox runs Python 3.11, where install.sh
    correctly refuses. Asserting rc==0 for all three would be asserting the
    host's Python version, not the validator -- so the Celina profiles assert
    "did not fail validation", which is exactly what changed here.
    """
    p = _run(["--profile", profile], home=home, accept=True)
    combined = p.stdout + p.stderr
    assert "Invalid --profile" not in combined
    assert "Empty --profile" not in combined
    if profile == "macos-only":
        assert p.returncode == 0, p.stdout[-300:]


# ---------------------------------------------------------------------------
# 2. Shell metacharacters in --name / --nickname
# ---------------------------------------------------------------------------

INJECTIONS = [
    "a;touch {m}",
    "$(touch {m})",
    "`touch {m}`",
    "a|touch {m}",
    "a&&touch {m}",
    "a > {m}",
]


@pytest.mark.parametrize("payload", INJECTIONS)
def test_name_with_shell_metacharacters_is_rejected(home, tmp_path, payload):
    marker = tmp_path / "pwned_name"
    value = payload.format(m=marker)
    p = _run(["--profile", "macos-only", "--name", value], home=home, accept=True)
    assert p.returncode == 2, (
        f"payload {value!r} accepted (rc={p.returncode}); "
        "install.sh must reject shell metacharacters in --name"
    )
    assert not marker.exists(), f"payload {value!r} executed"


@pytest.mark.parametrize("payload", INJECTIONS)
def test_nickname_with_shell_metacharacters_is_rejected(home, tmp_path, payload):
    marker = tmp_path / "pwned_nick"
    value = payload.format(m=marker)
    p = _run(["--profile", "macos-only", "--nickname", value], home=home)
    assert p.returncode == 2, f"payload {value!r} accepted (rc={p.returncode})"
    assert not marker.exists(), f"payload {value!r} executed"


def test_control_characters_in_name_are_rejected(home):
    p = _run(["--profile", "macos-only", "--name", "Ce\x07lina"], home=home)
    assert p.returncode == 2


def test_empty_name_is_rejected(home):
    p = _run(["--profile", "macos-only", "--name", ""], home=home)
    assert p.returncode == 2


def test_overlong_name_is_rejected(home):
    p = _run(["--profile", "macos-only", "--name", "x" * 200], home=home)
    assert p.returncode == 2


@pytest.mark.parametrize(
    "value",
    ["Celina", "Celly", "Nova", "Ada Lovelace", "O'Brien", "Jean-Luc", "A.B.", "Celina 2"],
)
def test_legitimate_names_still_accepted(home, value):
    """Validation must not reject plausible real names (spaces, hyphens, periods)."""
    p = _run(["--profile", "macos-only", "--name", value], home=home, accept=True)
    assert p.returncode == 0, f"legitimate name {value!r} rejected: {p.stdout[-300:]}"


# ---------------------------------------------------------------------------
# 2b. TARGET_USER / SUDO_USER with shell metacharacters
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("payload", ["nobody; touch {m}", "$(touch {m})", "a|touch {m}"])
def test_target_user_with_metacharacters_is_rejected(home, tmp_path, payload):
    marker = tmp_path / "pwned_user"
    value = payload.format(m=marker)
    p = _run(["--profile", "macos-only"], extra_env={"TARGET_USER": value}, home=home)
    assert p.returncode != 0, f"TARGET_USER {value!r} accepted"
    assert not marker.exists(), f"TARGET_USER {value!r} executed"


@pytest.mark.parametrize("payload", ["nobody; touch {m}", "$(touch {m})", "a|touch {m}"])
def test_sudo_user_with_metacharacters_is_rejected(home, tmp_path, payload):
    """SUDO_USER is the value common.sh actually derives TARGET_USER from."""
    marker = tmp_path / "pwned_sudo"
    value = payload.format(m=marker)
    p = _run(["--profile", "macos-only"], extra_env={"SUDO_USER": value}, home=home)
    assert p.returncode != 0, f"SUDO_USER {value!r} accepted (rc={p.returncode})"
    assert not marker.exists(), f"SUDO_USER {value!r} executed"
    # Must name the real problem, not the downstream "cannot resolve" symptom.
    assert "Invalid" in (p.stdout + p.stderr)


# ---------------------------------------------------------------------------
# 3. Unmatched --only selector
# ---------------------------------------------------------------------------


def test_unmatched_only_stage_exits_nonzero(home):
    p = _run(["--profile", "macos-only", "--only", "999"], home=home)
    assert p.returncode != 0, (
        "unmatched --only exited 0 (silently installed nothing): " + p.stdout[-300:]
    )


def test_unmatched_only_stage_exits_2(home):
    p = _run(["--profile", "macos-only", "--only", "999"], home=home)
    assert p.returncode == 2
    assert "999" in (p.stdout + p.stderr), "error must name the offending selector"


def test_partially_unmatched_only_list_is_rejected(home):
    """A list with one valid and one typo'd selector must not half-run."""
    p = _run(["--profile", "macos-only", "--only", "00,999"], home=home)
    assert p.returncode == 2, f"mixed --only list accepted (rc={p.returncode})"


def test_unmatched_only_runs_no_stages(home):
    """Nothing may execute before the selector is validated."""
    p = _run(["--profile", "macos-only", "--only", "999"], home=home)
    for stage_marker in ("▶ Stage", "🚀 Starting"):
        assert stage_marker not in p.stdout, f"work began before validation: {stage_marker}"


def test_valid_only_selectors_still_accepted(home):
    for selector in ("00", "00-preflight", "00-preflight.sh"):
        p = _run(["--profile", "macos-only", "--only", selector], home=home, accept=True)
        assert p.returncode == 0, f"valid selector {selector!r} rejected: {p.stdout[-300:]}"


def test_preset_only_lists_are_valid(home):
    """--system-only/--user-only build ONLY_LIST internally; the invariant that
    every number in them names a real stage must hold, or strict validation
    would break the presets."""
    for flag in ("--system-only", "--user-only"):
        p = _run(["--profile", "macos-only", flag], home=home, accept=True)
        assert p.returncode == 0, f"{flag} now fails validation: {p.stdout[-400:]}"


def test_multiple_valid_only_selectors_still_accepted(home):
    p = _run(["--profile", "macos-only", "--only", "00,99"], home=home, accept=True)
    assert p.returncode == 0, p.stdout[-300:]


# ---------------------------------------------------------------------------
# Regressions found clearing the ops-layer gate (#66).
# ---------------------------------------------------------------------------


def test_every_shell_metacharacter_class_is_rejected_in_name(home, tmp_path):
    """A blocklist that names `;` `` ` `` `|` `&` `$(` but not `<` `>` loses to
    plain output redirection. Assert the whole class in one place so adding a
    character to the allowlist cannot quietly re-open one of them."""
    marker = tmp_path / "owned"
    # Every payload here is inert as a name but active if it ever reaches a shell.
    payloads = [
        f"a > {marker}",     # redirect
        f"a < {marker}",     # redirect in
        f"a >> {marker}",    # append redirect
        f"a; touch {marker}",  # separator
        f"a {marker}" + "`",   # stray backtick
        "a\tb",              # tab
    ]
    for payload in payloads:
        p = _run(["--profile", "macos-only", "--name", payload], home=home)
        assert p.returncode == 2, f"--name accepted {payload!r} (rc={p.returncode})"
        assert "Invalid" in (p.stdout + p.stderr), payload
        assert not marker.exists(), f"payload executed: {payload!r}"


def test_apostrophe_name_still_accepted(home):
    """O'Brien must keep working: the apostrophe is inert inside double quotes,
    so an allowlist that rejects it would be a usability regression."""
    p = _run(["--profile", "macos-only", "--name", "O'Brien"], home=home, accept=True)
    assert p.returncode == 0, p.stdout[-300:]


def test_only_selector_error_names_the_offending_value(home):
    """A selector that matches nothing must say WHICH one, and exit 2.

    It previously fell through to the generic "no stages matched" message, so a
    typo looked like an empty filter rather than a bad argument.
    """
    p = _run(["--profile", "macos-only", "--only", "999"], home=home)
    assert p.returncode == 2, p.returncode
    assert "999" in (p.stdout + p.stderr), "error must name the offending selector"


def test_mixed_only_list_is_rejected_before_any_stage_runs(home):
    """"00,999" must not run stage 00 and then fail somewhere else."""
    p = _run(["--profile", "macos-only", "--only", "00,999"], home=home)
    assert p.returncode == 2, f"mixed --only list rc={p.returncode}"
    assert "999" in (p.stdout + p.stderr)
    assert "▶ Stage" not in p.stdout, "work began before the selector was validated"
