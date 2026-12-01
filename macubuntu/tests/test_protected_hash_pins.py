# Copyright 2026 Celina contributors.
"""The L7 protection pins must describe the bytes that are actually on disk.

``selfimprove/protected_hashes.json`` pins six security-critical modules. Any
rewrite of those files -- including a "harmless" ``ruff format`` -- silently
invalidates the pin and makes the L7 guard stop recognising the real file.

This happened once already: a repo-wide format run changed five of the six
pinned files (cosmetically, but the hashes no longer matched), so every
protected-path test failed and the pins were quietly wrong. The formatter is now
excluded from these files via ``[tool.ruff.format].exclude``; this test is the
second line of defence, because a pin test that only *reports* would not have
stopped it.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PIN_FILE = PROJECT_ROOT / "selfimprove" / "protected_hashes.json"
TOML = PROJECT_ROOT / "pyproject.toml"


def _pins() -> dict[str, str]:
    return json.loads(PIN_FILE.read_text(encoding="utf-8"))


def test_pin_file_is_not_empty() -> None:
    # Guard against a trivially-passing suite: if the pin file were emptied every
    # parametrised case below would disappear instead of failing.
    assert _pins(), "protected_hashes.json is empty; the pins cannot be verified"


@pytest.mark.parametrize("relative_path", sorted(_pins()))
def test_pinned_file_matches_its_pin(relative_path: str) -> None:
    """Byte-for-byte, sha256(file) must equal the pinned digest."""
    expected = _pins()[relative_path]
    target = PROJECT_ROOT / relative_path
    assert target.is_file(), f"pinned file is missing: {relative_path}"
    actual = hashlib.sha256(target.read_bytes()).hexdigest()
    assert actual == expected, (
        f"{relative_path} no longer matches its L7 pin.\n"
        f"  pinned: {expected}\n"
        f"  actual: {actual}\n"
        "The file was rewritten. Restore the pinned content rather than "
        "re-pinning, unless the change is a reviewed security fix."
    )


def test_formatter_excludes_every_pinned_file() -> None:
    """The formatter must be configured to skip all pinned modules.

    Verified through ruff's own resolved settings rather than by string-matching
    pyproject, so a typo'd key or a moved section cannot pass.
    """
    pins = _pins()
    config = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "ruff", "format", "--check", "features/celina/celina_pkg/"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if "No such file or directory" in config.stderr or "No module named" in config.stderr:
        pytest.skip("ruff is not installed in this interpreter")

    mentioned = [path for path in pins if path in config.stdout]
    assert mentioned == [], (
        "ruff format would rewrite hash-pinned files, which invalidates the L7 "
        f"pins: {mentioned}. Add them to [tool.ruff.format].exclude."
    )


def test_formatter_exclusion_is_scoped_to_the_formatter() -> None:
    """Lint must still cover the pinned modules; only the formatter skips them.

    Excluding them from `ruff check` would quietly drop security rules from the
    most security-critical files in the tree, which is the opposite of the goal.
    """
    assert "[tool.ruff.format]" in TOML.read_text(encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "ruff", "check", "--select", "CPY001", "features/celina/celina_pkg/approval.py"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if "No such file or directory" in result.stderr or "No module named" in result.stderr:
        pytest.skip("ruff is not installed in this interpreter")
    # A file excluded from lint yields no findings at all. approval.py has no
    # copyright header, so CPY001 fires iff lint is still examining it.
    combined = result.stdout + result.stderr
    assert "approval.py" in combined and "CPY001" in combined, (
        "ruff check no longer examines approval.py (no CPY001 finding); the "
        f"exclusion must be formatter-only, not global.\n{combined[:800]}"
    )
