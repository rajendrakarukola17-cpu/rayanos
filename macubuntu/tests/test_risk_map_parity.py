"""Risk-map / tool-schema parity gate (Agent 2, WP1).

TOOL_RISK_MAP must classify exactly the tools the model can select. A risk
entry for a tool with no schema/handler/manifest entry is dead vocabulary that
makes the preflight gate fail closed for the wrong reason; a schema tool with
no risk entry silently falls back to SECURITY_SENSITIVE, which is fail-closed
but unreviewed. Either way the maps drift apart, so the parity is enforced
here and in stages/00-preflight.sh (KNOWN_UNCLASSIFIED_RISK must stay empty).

History: `artemis_run_task` (Android automation via ADB — can install APKs,
send SMS, place calls, delete data) was risk-classified and in
ALWAYS_RECONFIRM_TOOLS, but never had a TOOL_SCHEMAS/handler/manifest entry,
so it was invisible to the model, ungated at dispatch, and the single
documented exception in the preflight reverse-parity check. It is internal
and unreachable; the entry was removed rather than registering the tool, which
would have exposed Android automation to the model (not authorized). If the
product decision later goes the other way, registering it again is a deliberate
PR that re-adds schema + handler + tier2 + tool_domains + signed manifest
entry + this test updated in the same change.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features" / "celina"))

from celina_pkg import approval, tools  # noqa: E402


def _schema_tool_names() -> set[str]:
    return {t["function"]["name"] for t in tools.TOOL_SCHEMAS}


def test_risk_map_matches_schema_tools_exactly() -> None:
    schema = _schema_tool_names()
    risk = set(approval.TOOL_RISK_MAP)
    assert schema - risk == set(), f"schemas missing from TOOL_RISK_MAP: {sorted(schema - risk)}"
    assert risk - schema == set(), f"TOOL_RISK_MAP declares tools with no schema: {sorted(risk - schema)}"


def test_risk_map_size_is_schema_size() -> None:
    assert len(approval.TOOL_RISK_MAP) == len(_schema_tool_names())


def test_artemis_run_task_is_not_a_reachable_model_tool() -> None:
    assert "artemis_run_task" not in approval.TOOL_RISK_MAP
    assert "artemis_run_task" not in approval.ALWAYS_RECONFIRM_TOOLS
    assert "artemis_run_task" not in _schema_tool_names()


def test_artemis_reconfirmation_is_unchanged_by_entry_removal() -> None:
    # Removing the ALWAYS_RECONFIRM_TOOLS entry must not weaken re-confirmation:
    # any SECURITY_SENSITIVE (the default class) still forces a fresh confirm.
    assert approval.requires_fresh_confirmation("artemis_run_task") is True
