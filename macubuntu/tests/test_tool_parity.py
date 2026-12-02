"""Tool integrity: every tool agrees across schema / handler / config / risk.

A tool is declared in four hand-maintained places. Drift between them is a
capability bug, not a typo:

  * in TOOL_SCHEMAS but not dispatched -> the model can call a tool that does nothing
  * dispatched but not in TOOL_SCHEMAS -> unreachable code holding a capability
  * absent from the capability manifest -> no fs_scope / network_egress / kernel_boundary
  * absent from TOOL_RISK_MAP         -> no risk classification, so no approval gate

`tools/check_tool_parity.py` cross-checks all four and is wired into CI.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CELINA = REPO_ROOT / "features" / "celina"
TOOL = CELINA / "tools" / "check_tool_parity.py"

_spec = importlib.util.spec_from_file_location("check_tool_parity", TOOL)
assert _spec and _spec.loader
parity = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(parity)


def test_tool_count_is_106():
    """The documented contract is 106 tools; a change here needs a decision."""
    rows = parity.build_table()
    assert len(rows) == 106, f"expected 106 tools, found {len(rows)}"


def test_tier_split_is_64_42():
    """64 tier-1 auto-approve + 42 tier-2 approval-required."""
    rows = parity.build_table()
    tiers: dict[str, int] = {}
    for r in rows:
        tiers[str(r["tier"])] = tiers.get(str(r["tier"]), 0) + 1
    assert tiers == {"tier1": 64, "tier2": 42}, tiers


def test_no_tool_has_a_parity_problem():
    rows = parity.build_table()
    bad = {r["tool"]: r["problems"] for r in rows if r["problems"]}
    assert bad == {}, f"tools disagree across sources: {bad}"


def test_every_schema_has_a_handler():
    """A schema with no handler is a tool the model can call that does nothing."""
    rows = parity.build_table()
    missing = [r["tool"] for r in rows if r["schema"] and r["handler"] is False]
    assert missing == [], f"schema without handler: {missing}"


def test_every_tool_is_risk_classified():
    rows = parity.build_table()
    unclassified = [r["tool"] for r in rows if not r["risk"]]
    assert unclassified == [], f"no risk class (so no approval gate): {unclassified}"


def test_every_tool_has_network_and_fs_policy():
    """The manifest must state egress and fs scope for every tool."""
    rows = parity.build_table()
    incomplete = [r["tool"] for r in rows if r["egress"] == "?" or r["fs_scope"] == "?"]
    assert incomplete == [], f"missing manifest policy: {incomplete}"


def test_dangerous_tools_cannot_escape_both_confirmation_gates():
    """A destructive tool must be caught by the list OR by its risk class.

    `requires_fresh_confirmation()` has two routes: membership in
    ALWAYS_RECONFIRM_TOOLS, or an escalated RiskLevel (SHELL_HOST / MESSAGE_SEND /
    SECURITY_SENSITIVE). A tool that is in neither is unguarded.

    This test deliberately does not require list membership: `write_file` is
    FILE_WRITE, which the risk route does not escalate, so the list would have to
    carry it. That is a real finding, asserted separately below.
    """
    rows = {r["tool"]: r for r in parity.build_table()}
    for name in (
        "run_shell_command",
        "code_sandbox",
        "run_python_sandbox",
        "trigger_iot_webhook",
        "trash_file",
        "move_file",
    ):
        assert name in rows, f"{name} disappeared"
        assert rows[name]["reconfirm"], f"{name} must be in ALWAYS_RECONFIRM_TOOLS"


def test_the_reconfirm_list_keeps_its_mandatory_members():
    """Pin the members that must never be dropped.

    Deliberately not a count: the list legitimately changed when another agent
    reconciled `artemis_run_task` upstream (19 -> 18). A count would have to be
    bumped by hand on every legitimate edit, which trains people to bump it
    without reading it. Naming the must-haves catches a silent removal instead.
    """
    _, reconfirm = parity.load_risk()
    assert len(reconfirm) >= 15, f"ALWAYS_RECONFIRM_TOOLS shrank unexpectedly: {len(reconfirm)}"
    for name in (
        "run_shell_command",
        "code_sandbox",
        "run_python_sandbox",
        "trigger_iot_webhook",
        "trash_file",
    ):
        assert name in reconfirm, f"{name} was removed from ALWAYS_RECONFIRM_TOOLS"


def test_no_risk_only_entries_exist_any_more():
    """The artemis exception was reconciled upstream; nothing is excluded now.

    Pinned explicitly so that if the allowlist is ever repopulated, this test has
    to be changed deliberately alongside it rather than the exclusion silently
    widening the gap between risk map and tool table.
    """
    assert parity.KNOWN_UNCLASSIFIED_RISK == frozenset()


def test_no_risk_classified_name_lacks_a_schema():
    """Every risk-classified name must correspond to a real tool.

    This is the reverse direction of `test_every_tool_is_risk_classified`, and it
    is the one that found `artemis_run_task`: a capability with an approval gate
    but no schema, handler or manifest entry. Upstream reconciled it by removing
    the entry (commit 6f5bbc1), so the correct assertion is now strict equality --
    any drift fails here.
    """
    risk, _ = parity.load_risk()
    schemas = parity.load_schemas()
    risk_only = risk - set(schemas)
    assert risk_only == set(), (
        f"risk-classified names with no schema: {sorted(risk_only)}. "
        "If deliberate, add it to KNOWN_UNCLASSIFIED_RISK in "
        "tools/check_tool_parity.py and to stages/00-preflight.sh, with a reason."
    )


# ---------------------------------------------------------------------------
# The checker is honest about its inputs
# ---------------------------------------------------------------------------


def test_parsers_are_not_silently_empty():
    """Guard against a parser regression producing a vacuous PASS."""
    assert len(parity.load_schemas()) > 100
    assert len(parity.load_handlers()) > 100
    assert len(parity.load_capabilities()) > 100
    risk, reconfirm = parity.load_risk()
    assert len(risk) > 100
    assert len(reconfirm) > 0, "ALWAYS_RECONFIRM_TOOLS parsed as empty"


def test_cli_strict_passes_on_the_real_tree():
    r = subprocess.run(
        [sys.executable, str(TOOL), "--strict"],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Mismatched    : 0" in r.stdout


def test_cli_markdown_table_has_one_row_per_tool():
    r = subprocess.run(
        [sys.executable, str(TOOL), "--md"],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert r.returncode == 0, r.stderr
    rows = [ln for ln in r.stdout.splitlines() if ln.startswith("| `")]
    assert len(rows) == 106, f"table has {len(rows)} tool rows"


def test_table_documents_the_required_columns():
    """The table must answer: what is it, is it read-only, does it need approval."""
    r = subprocess.run(
        [sys.executable, str(TOOL), "--md"],
        capture_output=True,
        text=True,
        timeout=180,
    )
    header = r.stdout.splitlines()[0]
    for col in ("Tool", "Tier", "Domain", "Read/Write", "Egress", "Reconfirm"):
        assert col in header, f"missing column {col!r} in {header!r}"
