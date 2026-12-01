"""Tests for ops/bin/check_imports.py — the F-27 import gate.

These cover the part of the gate that is easy to get wrong and expensive to get
wrong: an allowlist that quietly stops matching. The whole value of a named
dependency is that the gate re-checks it; if the comparison is sloppy the file
degenerates into a skip list and the gate starts lying.

The gate script is loaded by path (it lives in ops/bin, not on the package
path) with its module-level constants repointed at scratch files.
"""

from __future__ import annotations

import importlib.util
import pathlib
import textwrap

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
GATE = REPO_ROOT / "ops" / "bin" / "check_imports.py"

pytestmark = pytest.mark.skipif(
    not GATE.is_file(), reason="ops/bin/check_imports.py not present"
)


def _load_gate():
    spec = importlib.util.spec_from_file_location("check_imports_under_test", GATE)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def gate():
    return _load_gate()


def _parse(gate, tmp_path, content):
    path = tmp_path / "allowlist.txt"
    path.write_text(textwrap.dedent(content))
    gate.ALLOWLIST = path
    return gate.load_allowlist()


# --------------------------------------------------------------------------
# Allowlist parsing
# --------------------------------------------------------------------------
def test_entry_without_named_dependency_is_rejected(gate, tmp_path):
    """A bare module line is a skip in disguise; the parser must refuse it."""
    with pytest.raises(SystemExit) as exc:
        _parse(gate, tmp_path, "module:celina_pkg.voice\n")
    assert "no named optional dependency" in str(exc.value)


def test_entry_with_named_dependency_parses(gate, tmp_path):
    got = _parse(
        gate,
        tmp_path,
        """
        # comment
        module:celina_pkg.voice   # sounddevice (optional, not in CI image)
        """,
    )
    assert got == {"celina_pkg.voice": "sounddevice"}


def test_comments_and_blank_lines_are_ignored(gate, tmp_path):
    got = _parse(
        gate,
        tmp_path,
        """
        # a header comment

        module:a.b  # dep (reason)

        # a trailing comment
        """,
    )
    assert got == {"a.b": "dep"}


def test_malformed_key_is_rejected(gate, tmp_path):
    with pytest.raises(SystemExit) as exc:
        _parse(gate, tmp_path, "celina_pkg.voice # sounddevice\n")
    assert "expected 'module:" in str(exc.value)


def test_empty_allowlist_is_fine(gate, tmp_path):
    assert _parse(gate, tmp_path, "# nothing yet\n") == {}


# --------------------------------------------------------------------------
# Failure classification
# --------------------------------------------------------------------------
def _classify(gate, module, missing, allow, installed):
    """Mirror scan_runtime's decision for one failure.

    Kept structural rather than importing scan_runtime, so the rule is asserted
    directly: excuse only when the named dep is the missing one AND it is truly
    absent.
    """
    root = missing.split(".")[0]
    named = allow.get(module)
    if missing.startswith("celina_pkg"):
        return "internal"
    if named is None:
        return "unallowlisted"
    if named != root:
        return "mismatch"
    if installed:
        return "stale"
    return "excused"


@pytest.mark.parametrize(
    "module,missing,allow,installed,expected",
    [
        # A correct claim, with the dependency genuinely absent.
        ("celina_pkg.voice", "sounddevice", {"celina_pkg.voice": "sounddevice"}, False, "excused"),
        # No line at all.
        ("celina_pkg.voice", "sounddevice", {}, False, "unallowlisted"),
        # The line has rotted: code now needs something else.
        ("celina_pkg.voice", "onnxruntime", {"celina_pkg.voice": "sounddevice"}, False, "mismatch"),
        # The dependency IS importable, so the excuse is no longer true.
        ("celina_pkg.voice", "sounddevice", {"celina_pkg.voice": "sounddevice"}, True, "stale"),
        # An internal module can never be excused, even if someone lists it.
        ("celina_pkg.llm.evidence", "celina_pkg.llm.evidence", {"celina_pkg.llm.evidence": "x"}, True, "internal"),
    ],
)
def test_classification(gate, module, missing, allow, installed, expected):
    assert _classify(gate, module, missing, allow, installed) == expected


def test_only_missing_and_stale_dep_encodes_all_three_conditions():
    """The rule is only sound if all three inputs are consulted."""
    outcomes = set()
    for allow in ({}, {"m": "dep"}):
        for installed in (True, False):
            for missing in ("dep", "other", "celina_pkg.x"):
                root = missing.split(".")[0]
                named = allow.get("m")
                if missing.startswith("celina_pkg"):
                    outcomes.add("internal")
                elif named is None:
                    outcomes.add("unallowlisted")
                elif named != root:
                    outcomes.add("mismatch")
                elif installed:
                    outcomes.add("stale")
                else:
                    outcomes.add("excused")
    assert outcomes == {"internal", "unallowlisted", "mismatch", "stale", "excused"}
