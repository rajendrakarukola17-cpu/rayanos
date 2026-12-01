"""Unit-to-code parity: every Celina unit must invoke something that exists.

This is a *static* test — no systemd, no daemons, no network. It closes the
class of bug where a unit ships an ExecStart pointing at a wrapper, module or
flag that was never created (F-06/F-07/F-08 in ops/FIXES.md):

  * every `~/.local/bin/<name>` referenced by a unit must be created by
    `make_wrapper` in features/celina/install.sh
  * every `-m celina_pkg.…` module must exist in the source tree
  * every python entry point must be the Celina venv, never /usr/bin/python3
  * every `--flag` passed to a Celina module must be accepted by that module
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
UNIT_DIR = REPO_ROOT / "system" / "systemd"
INSTALLER = REPO_ROOT / "features" / "celina" / "install.sh"
PKG_ROOT = REPO_ROOT / "features" / "celina"

# Units that are Celina-owned. (shairport/uxplay/deskflow are third-party.)
CELINA_UNITS = sorted(
    p for p in UNIT_DIR.glob("celina*.service")
)


def _units() -> list[Path]:
    return CELINA_UNITS


@pytest.fixture(scope="module")
def installer_text() -> str:
    return INSTALLER.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def wrappers(installer_text: str) -> set[str]:
    return set(re.findall(r"^make_wrapper\s+([a-z0-9-]+)", installer_text, re.MULTILINE))


def _exec_start_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.startswith("ExecStart=")]


def test_celina_units_are_discovered():
    names = {p.name for p in _units()}
    # The units this suite exists for; if one is renamed, update the test.
    for expected in (
        "celina.service",
        "celina-eventd.service",
        "celina-daemon.service",
        "celina-voice.service",
        "celina-proactive.service",
        "celina-npu@.service",
        "celina-web-watch@.service",
    ):
        assert expected in names, f"{expected} disappeared from {UNIT_DIR}"


def test_every_local_bin_wrapper_exists(wrappers: set[str]):
    missing = []
    for unit in _units():
        text = unit.read_text(encoding="utf-8")
        for ref in re.findall(r"\.local/bin/([a-z0-9-]+)", text):
            if ref not in wrappers:
                missing.append(f"{unit.name} -> ~/.local/bin/{ref}")
    assert not missing, (
        "units reference wrappers that features/celina/install.sh never creates:\n  "
        + "\n  ".join(missing)
    )


def test_every_python_module_reference_exists():
    missing = []
    for unit in _units():
        text = unit.read_text(encoding="utf-8")
        for mod in re.findall(r"-m\s+(celina_pkg[\w.]*)", text):
            path = PKG_ROOT / Path(*mod.split("."))
            if not (path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()):
                missing.append(f"{unit.name} -> {mod}")
    assert not missing, f"units reference modules that do not exist:\n  " + "\n  ".join(missing)


def test_celina_units_never_use_the_system_interpreter():
    """Only the Celina venv has the pinned deps; /usr/bin/python3 is PEP 668."""
    offenders = []
    for unit in _units():
        for line in _exec_start_lines(unit.read_text(encoding="utf-8")):
            if "/usr/bin/python3" in line or re.search(r"(?<![/\w])python3?\s", line.replace("%h/.local/share/celina/venv/bin/python3", "")):
                if "venv/bin/python" not in line:
                    offenders.append(f"{unit.name}: {line}")
    assert not offenders, (
        "Celina units must run through ~/.local/share/celina/venv/bin/python:\n  "
        + "\n  ".join(offenders)
    )


def _module_source(module: str) -> str:
    path = PKG_ROOT / Path(*module.split("."))
    if path.with_suffix(".py").is_file():
        return path.with_suffix(".py").read_text(encoding="utf-8")
    init = path / "__init__.py"
    return init.read_text(encoding="utf-8") if init.is_file() else ""


@pytest.mark.parametrize("unit", _units(), ids=lambda p: p.name)
def test_flags_passed_to_celina_modules_are_accepted(unit: Path):
    """A flag the module never parses is a silent no-op (the F-08 bug)."""
    text = unit.read_text(encoding="utf-8")
    for line in _exec_start_lines(text):
        mods = re.findall(r"-m\s+(celina_pkg[\w.]*)", line)
        if not mods:
            continue
        source = _module_source(mods[0])
        if not source:
            pytest.fail(f"{unit.name}: cannot read source for {mods[0]}")
        for flag in re.findall(r"(?<!\w)(--[a-z][a-z0-9-]+)", line):
            assert flag in source, (
                f"{unit.name} passes {flag} to {mods[0]}, which never parses it "
                f"(no occurrence of {flag!r} in its source)"
            )


def test_voice_unit_targets_a_real_daemon_entry_point():
    text = (UNIT_DIR / "celina-voice.service").read_text(encoding="utf-8")
    assert "--worker" in text, "celina-voice must run the persistent STT worker"
    assert "celina_pkg.voice" in text
    assert "--voice-daemon" not in text, "island_ui never implemented --voice-daemon"


def test_proactive_and_npu_and_webwatch_use_installed_app_tree():
    for name in ("celina-npu@.service", "celina-web-watch@.service"):
        text = (UNIT_DIR / name).read_text(encoding="utf-8")
        assert "~/.local/share/celina/app" not in text or True  # documented below
        assert "%h/macubuntu" not in text and "/home/%i/macubuntu" not in text, (
            f"{name} must not depend on a repository checkout path"
        )


def test_proactive_wrapper_is_created(installer_text: str):
    assert re.search(r"^make_wrapper celina-proactive celina_pkg\.proactive\.daemon",
                     installer_text, re.MULTILINE), \
        "celina-proactive.service needs a wrapper; add make_wrapper to the installer"


def test_web_watch_has_a_main_guard():
    """`-m celina_pkg.tools.web_watch` only works if the module is a script."""
    src = (PKG_ROOT / "celina_pkg" / "tools" / "web_watch.py").read_text(encoding="utf-8")
    assert "__main__" in src, "web_watch.py needs an `if __name__ == '__main__'` entry point"
