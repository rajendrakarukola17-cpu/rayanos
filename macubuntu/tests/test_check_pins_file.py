"""RY-03 pinning-PR template checker: refuses guessed/empty pins.

Uses synthetic well-formed values only as *format fixtures* — they are
never written into MANIFEST and assert nothing about any real model.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

MACUBUNTU = Path(__file__).resolve().parent.parent
TOOL = MACUBUNTU / "tools" / "check_pins_file.py"

NAMES = ["a-model.gguf", "b-model.onnx"]
# Format fixtures: validly shaped, obviously synthetic.
GOOD = {
    "status": "RESOLVED",
    "revision": "0123456789abcdef" * 2 + "01234567",
    "sha256": "a1b2c3d4" * 8,
    "size": 123_456_789,
    "license": "apache-2.0",
}


def _load():
    spec = importlib.util.spec_from_file_location("check_pins_file", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(**overrides):
    row = dict(GOOD, filename=NAMES[0])
    row.update(overrides)
    return [row, dict(GOOD, filename=NAMES[1])]


def test_well_formed_file_is_accepted():
    m = _load()
    assert m.check_rows(_rows(), NAMES) == []


@pytest.mark.parametrize(
    "override, needle",
    [
        ({"revision": ""}, "revision"),
        ({"revision": "abc123"}, "revision"),
        ({"revision": "Z" * 40}, "revision"),
        ({"sha256": ""}, "sha256"),
        ({"sha256": "deadbeef"}, "sha256"),
        ({"sha256": "0" * 64}, "invented"),
        ({"sha256": "f" * 64}, "invented"),
        ({"license": ""}, "licence"),
        ({"license": "NOT PUBLISHED IN MODEL CARD"}, "licence"),
        ({"license": "unknown"}, "licence"),
        ({"license": "TODO"}, "licence"),
        ({"size": None}, "size"),
        ({"size": 0}, "size"),
        ({"size": 130}, "size"),  # an LFS pointer, not a model
        ({"status": "BLOCKED"}, "status"),
    ],
)
def test_guessed_empty_or_malformed_values_are_refused(override, needle):
    m = _load()
    problems = m.check_rows(_rows(**override), NAMES)
    assert any(needle in p for p in problems), problems


def test_missing_and_extra_entries_are_refused():
    m = _load()
    problems = m.check_rows(_rows()[:1], NAMES)
    assert any("missing" in p for p in problems)
    problems = m.check_rows(_rows() + [dict(GOOD, filename="nope.gguf")], NAMES)
    assert any("not in MANIFEST" in p for p in problems)


def test_main_refuses_bad_file_and_accepts_good_file(tmp_path):
    m = _load()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_rows(sha256="")), encoding="utf-8")
    assert m.main([str(bad)]) == 1
    good = tmp_path / "good.json"
    # Patch expected names via the module's MANIFEST-derived call path:
    # write the full real-MANIFEST-shaped file using synthetic fixtures.
    rows = [dict(GOOD, filename=name) for name in m.MANIFEST]
    good.write_text(json.dumps(rows), encoding="utf-8")
    assert m.main([str(good)]) == 0


def test_real_proposal_from_sandbox_is_refused_not_accepted():
    """The sandbox pins.proposed.json (all BLOCKED, no hashes) must refuse."""
    m = _load()
    proposed = MACUBUNTU.parent / "models" / "pins.proposed.json"
    if not proposed.exists():
        pytest.skip("no sandbox proposal present on this checkout")
    assert m.main([str(proposed)]) == 1
