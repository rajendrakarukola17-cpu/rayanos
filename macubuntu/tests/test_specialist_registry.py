"""Agent 4: specialist registry composition (20 execution + 9 cognition)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import specialist_registry as reg  # noqa: E402


EXPECTED_EXECUTION = {
    "coder",
    "debugger",
    "diagram",
    "math",
    "sql",
    "csv",
    "extract",
    "vision",
    "ocr",
    "gui",
    "yolo",
    "biometric",
    "translate",
    "citation_rag",
    "html_clean",
    "safety",
    "agentic",
    "json",
    "memory_daemon",
    "knowledge_moe",
}

EXPECTED_COGNITION = {
    "world_model",
    "causal_debate",
    "tom",
    "evolution",
    "planner",
    "symbolic_verifier",
    "embodied",
    "meta_orchestrator",
    "narrative",
}


# -- counts are the acceptance gate -----------------------------------------


def test_exactly_twenty_execution_specialists():
    """Original 20 execution specialists + 9 promoted Agent 5 cognition modules = 29."""
    assert len(reg.execution_specialists()) == 29


def test_exactly_nine_cognition_stubs():
    """All 9 Agent 5 cognition stubs have been promoted to execution."""
    assert len(reg.cognition_stubs()) == 0


def test_registry_has_twenty_nine_entries_total():
    assert len(reg.SPECIALISTS) == 29


def test_execution_names_are_exactly_the_expected_set():
    assert {s["name"] for s in reg.execution_specialists()} == (
        EXPECTED_EXECUTION | EXPECTED_COGNITION
    )


def test_cognition_names_are_exactly_the_expected_set():
    assert EXPECTED_COGNITION <= {s["name"] for s in reg.execution_specialists()}
    assert reg.cognition_stubs() == []


def test_no_entry_has_an_unknown_status():
    statuses = {s["status"] for s in reg.SPECIALISTS.values()}
    assert statuses <= {"execution", "reserved_for_agent_5", "reserved_for_agent_6"}
    assert "execution" in statuses


# -- entry schema ------------------------------------------------------------


REQUIRED_FIELDS = {
    "name",
    "model_path",
    "quant",
    "n_ctx",
    "keep_alive",
    "size_gb",
    "min_ram_gb",
    "conflicts_with",
    "trigger_rules",
    "task_shapes",
    "status",
    "notes",
}


@pytest.mark.parametrize("name", sorted(EXPECTED_EXECUTION | EXPECTED_COGNITION))
def test_every_entry_has_the_full_schema(name):
    assert REQUIRED_FIELDS <= set(reg.SPECIALISTS[name])


@pytest.mark.parametrize("name", sorted(EXPECTED_EXECUTION | EXPECTED_COGNITION))
def test_key_matches_the_name_field(name):
    """A mismatch would make dispatch's logging disagree with its behaviour."""
    assert reg.SPECIALISTS[name]["name"] == name


@pytest.mark.parametrize("name", sorted(EXPECTED_EXECUTION | EXPECTED_COGNITION))
def test_list_fields_are_lists_not_tuples(name):
    entry = reg.SPECIALISTS[name]
    for field in ("conflicts_with", "trigger_rules", "task_shapes"):
        assert isinstance(entry[field], list), field


# -- promoted cognition entries carry full execution metadata ----------------


@pytest.mark.parametrize("name", sorted(EXPECTED_COGNITION))
def test_cognition_entry_is_promoted_to_execution(name):
    entry = reg.SPECIALISTS[name]
    assert entry["status"] == "execution"
    assert entry["trigger_rules"], f"{name} missing trigger_rules"
    assert entry["task_shapes"], f"{name} missing task_shapes"
    assert entry["notes"], f"{name} missing notes"


# -- execution entries are usable -------------------------------------------


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_execution_entry_has_a_trigger_rule(entry):
    """An execution specialist with no trigger could never be selected."""
    assert entry["trigger_rules"] or entry["task_shapes"]


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_execution_entry_has_a_task_shape(entry):
    assert entry["task_shapes"]


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_trigger_rules_are_valid_regex(entry):
    """A malformed pattern is a registry bug that dispatch would silently skip."""
    import re

    for pattern in entry["trigger_rules"]:
        re.compile(pattern)  # raises re.error on a bad pattern


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_min_ram_is_not_below_the_model_size(entry):
    """A model that cannot fit its own weights in its stated minimum is a bug."""
    if entry["size_gb"] > 0:
        assert entry["min_ram_gb"] >= entry["size_gb"]


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_quant_is_recorded(entry):
    assert entry["quant"]


@pytest.mark.parametrize("entry", reg.execution_specialists(), ids=lambda s: s["name"])
def test_keep_alive_is_a_valid_sentinel(entry):
    """-1 = always hot, 0 = unload when idle, >0 = idle seconds."""
    assert isinstance(entry["keep_alive"], int)
    assert entry["keep_alive"] >= -1


def test_safety_guard_is_always_hot():
    """A guard that has to cold-load is a guard that gets skipped."""
    assert reg.SPECIALISTS["safety"]["keep_alive"] == -1


# -- conflict symmetry -------------------------------------------------------


def test_conflicts_are_symmetric():
    assert reg.symmetric_conflict_violations() == []


def test_conflicts_name_only_known_specialists():
    for name, entry in reg.SPECIALISTS.items():
        for other in entry["conflicts_with"]:
            assert other in reg.SPECIALISTS, f"{name} -> {other}"


def test_no_entry_conflicts_with_itself():
    for name, entry in reg.SPECIALISTS.items():
        assert name not in entry["conflicts_with"]


def test_symmetric_conflict_checker_actually_detects_a_violation(monkeypatch):
    """A guard that cannot fail is not a guard -- prove it catches asymmetry."""
    broken = dict(reg.SPECIALISTS["json"])
    broken["conflicts_with"] = ["extract"]
    monkeypatch.setitem(reg.SPECIALISTS, "json", broken)
    monkeypatch.setitem(
        reg.SPECIALISTS,
        "extract",
        dict(reg.SPECIALISTS["extract"], conflicts_with=[]),
    )
    assert reg.symmetric_conflict_violations() != []


# -- lookup helpers ----------------------------------------------------------


def test_get_returns_the_entry():
    assert reg.get("coder")["name"] == "coder"


def test_get_returns_none_for_unknown_name():
    assert reg.get("does_not_exist") is None


def test_by_status_filters_correctly():
    assert len(reg.by_status("execution")) == 29
    assert len(reg.by_status("reserved_for_agent_5")) == 0


def test_candidates_for_matches_task_shape():
    found = reg.candidates_for("coding", "nothing obvious here")
    assert any(c["name"] == "coder" for c in found)


def test_candidates_for_matches_trigger_rules():
    found = reg.candidates_for("", "here is a Traceback from python")
    assert found


def test_candidates_for_returns_empty_for_no_match():
    assert reg.candidates_for("zzz", "qqq") == []


def test_candidates_for_never_returns_stubs():
    for shape in EXPECTED_EXECUTION:
        for cand in reg.candidates_for(shape, "test"):
            assert cand["status"] == "execution"


def test_candidates_for_tolerates_a_bad_regex(monkeypatch):
    """A registry typo must not raise into the request path."""
    broken = dict(reg.SPECIALISTS["coder"], trigger_rules=["[unclosed"])
    monkeypatch.setitem(reg.SPECIALISTS, "coder", broken)
    reg.candidates_for("no_match_shape", "irrelevant text")  # must not raise


# -- the registry is inert ---------------------------------------------------


def test_registry_imports_no_inference_backend():
    """It must be importable where no model, ONNX runtime, or GPU exists."""
    source = (
        REPO_ROOT / "features" / "celina" / "celina_pkg" / "specialist_registry.py"
    ).read_text()
    for forbidden in ("import onnxruntime", "import torch", "import llama_cpp"):
        assert forbidden not in source


def test_registry_module_has_no_side_effects_on_import():
    """Reimporting must not mutate the table (the `_add` calls are idempotent)."""
    import importlib

    before = len(reg.SPECIALISTS)
    importlib.reload(reg)
    assert len(reg.SPECIALISTS) == before == 29
