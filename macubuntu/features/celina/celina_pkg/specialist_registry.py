"""Specialist registry: a lookup table describing how to load optional models.

This module is deliberately inert. It downloads nothing, loads nothing, and
imports no inference code. Each entry is a description of *how* a specialist
would be run if its model happened to be on disk -- the deciding happens in
`dispatch.py`, at request time, against the real filesystem and the real RAM.

Keeping it inert matters for two reasons. It is importable in a sandbox with
no models at all (which is what makes the registry testable here), and a
corrupt or half-written entry can never break the router's import: the failure
surfaces at dispatch, where it can fall back to the Main Brain.

Two kinds of entry:

* ``status == "execution"`` -- 20 specialists that can be dispatched today.
* ``status == "reserved_for_agent_5"`` -- 9 cognition stubs. Their
  ``trigger_rules`` and ``task_shapes`` are intentionally empty: Agent 5 owns
  those decisions, and filling in guessed triggers here would mean the router
  started selecting cognition models that do not exist yet.

``conflicts_with`` is symmetric by construction and asserted symmetric by
``test_registry_conflicts.py``. Two specialists conflict when loading both at
once would exceed the RAM of the smallest tier that can run either of them.
"""

from __future__ import annotations

import copy
import logging
import os
from pathlib import Path
import tempfile
from typing import Any

try:
    import yaml
except ImportError:
    yaml = None

log = logging.getLogger(__name__)
REGISTRY_PATH = Path(__file__).resolve().parent.parent / "models" / "models.yaml"

# Shared defaults so the 29 entries below stay readable and consistent. An
# entry only overrides what genuinely differs.
_DEFAULT_N_CTX = 8192
_COLD = 0  # unload when idle: the 8 GB rule needs the RAM back immediately
_ALWAYS_HOT = -1

# Registry entries. Keyed by name; `SPECIALISTS[name]["name"] == name` holds for
# every entry and is asserted, because a mismatch would make dispatch's logging
# disagree with its behaviour.
SPECIALISTS: dict[str, dict[str, Any]] = {}


def _add(
    name: str,
    *,
    model_path: str,
    quant: str,
    size_gb: float,
    min_ram_gb: float,
    conflicts_with: list[str],
    trigger_rules: list[str],
    task_shapes: list[str],
    status: str = "execution",
    n_ctx: int = _DEFAULT_N_CTX,
    keep_alive: int = _COLD,
    notes: str = "",
) -> None:
    """Register one specialist. Internal -- the table is the public interface."""
    SPECIALISTS[name] = {
        "name": name,
        "model_path": model_path,
        "quant": quant,
        "n_ctx": n_ctx,
        "keep_alive": keep_alive,
        "size_gb": size_gb,
        "min_ram_gb": min_ram_gb,
        "conflicts_with": list(conflicts_with),
        "trigger_rules": list(trigger_rules),
        "task_shapes": list(task_shapes),
        "status": status,
        "notes": notes,
        "enabled": True,
    }


# ---------------------------------------------------------------------------
# 20 execution specialists
#
# min_ram_gb is size_gb plus 1-2 GB of headroom for the KV cache (which grows
# with n_ctx) and the OS. It is deliberately not "size + 0.5": a specialist
# that technically fits and then swaps is slower than the Main Brain it was
# supposed to beat, so the floor is set where the load is actually worthwhile.
# ---------------------------------------------------------------------------

_add(
    "coder",
    model_path="models/qwen3.5-coder-7b-q4.gguf",
    quant="Q4_K_M",
    size_gb=4.4,
    min_ram_gb=8.0,
    conflicts_with=["math", "sql", "csv", "knowledge_moe"],
    trigger_rules=[r"```", r"Traceback", r"def\s+\w+", r"import\s+", r"\bclass\s+\w+"],
    task_shapes=["coding", "debug"],
)

_add(
    "debugger",
    model_path="models/phi-4-mini-3.8b-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.5,
    min_ram_gb=6.0,
    conflicts_with=["math", "citation_rag"],
    trigger_rules=[
        r"Traceback",
        r"\bError:",
        r"segmentation fault",
        r"\bwhy (does|is)\b.*\b(fail|break)",
    ],
    task_shapes=["debug"],
)

_add(
    "diagram",
    model_path="models/qwen2.5-coder-3b-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.0,
    min_ram_gb=5.0,
    conflicts_with=["csv", "vision"],
    trigger_rules=[
        r"\b(mermaid|plantuml|graphviz)\b",
        r"\bdraw\b.*\b(diagram|flowchart)\b",
        r"->.*->",
    ],
    task_shapes=["diagram"],
)

_add(
    "math",
    model_path="models/skywork-or1-math-7b-q4.gguf",
    quant="Q4_K_M",
    size_gb=4.7,
    min_ram_gb=8.0,
    conflicts_with=["coder", "debugger", "sql", "knowledge_moe"],
    trigger_rules=[r"\bintegral\b", r"\bderivative\b", r"\\frac", r"\bprove\b", r"\bsolve for\b"],
    task_shapes=["math"],
)

_add(
    "sql",
    model_path="models/llama-3.2-3b-sql-instruct-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.0,
    min_ram_gb=5.0,
    conflicts_with=["coder", "math"],
    trigger_rules=[r"\bSELECT\b.*\bFROM\b", r"\bJOIN\b", r"\bGROUP BY\b", r"\bCREATE TABLE\b"],
    task_shapes=["sql"],
)

_add(
    "csv",
    model_path="models/tablegpt2-7b-q4.gguf",
    quant="Q4_K_M",
    size_gb=4.4,
    min_ram_gb=8.0,
    conflicts_with=["coder", "diagram", "knowledge_moe"],
    trigger_rules=[
        r"\.csv\b",
        r"\bdataframe\b",
        r"\bcolumns?\b.*\brows?\b",
        r"\bpivot\b",
    ],
    task_shapes=["data"],
)

_add(
    "extract",
    model_path="models/nuextract-1.5-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.3,
    min_ram_gb=6.0,
    conflicts_with=["html_clean", "ocr", "json"],
    trigger_rules=[r"\bextract\b", r"\bpull out\b", r"\bparse\b.*\b(json|fields?)\b"],
    task_shapes=["extraction"],
)

_add(
    "vision",
    model_path="models/qwen3.5-2b-vision-q4.gguf",
    quant="Q4_K_M",
    size_gb=1.9,
    min_ram_gb=5.0,
    conflicts_with=["diagram", "ocr", "gui"],
    trigger_rules=[
        r"\b(this|the) (image|photo|picture|screenshot)\b",
        r"\bwhat('s| is) in (the|this)\b",
    ],
    task_shapes=["vision"],
    notes="needs the mmproj companion file; see models/specialists/vision.md",
)

_add(
    "ocr",
    model_path="models/paddleocr-vl-0.9b-q4.gguf",
    quant="Q4_K_M",
    size_gb=1.0,
    min_ram_gb=4.0,
    conflicts_with=["extract", "vision"],
    trigger_rules=[r"\bocr\b", r"\btranscribe\b.*\b(scanned|pdf|image)\b", r"\bread the text\b"],
    task_shapes=["ocr"],
)

_add(
    "gui",
    model_path="models/lfm2.5-vl-3b-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.0,
    min_ram_gb=5.0,
    conflicts_with=["vision"],
    trigger_rules=[r"\bclick\b.*\b(button|menu)\b", r"\bscreenshot\b.*\bwhere\b"],
    task_shapes=["gui"],
)

_add(
    "yolo",
    model_path="models/yolov11-nano.onnx",
    quant="FP16",
    size_gb=0.006,
    min_ram_gb=2.0,
    conflicts_with=[],
    trigger_rules=[r"\bdetect\b.*\b(objects?|people|cars?)\b", r"\bbounding box"],
    task_shapes=["detection"],
    notes="ONNX runtime, not llama-server; dispatch only reports it is present",
)

_add(
    "biometric",
    model_path="models/speechbrain-ecapa.onnx",
    quant="FP32",
    size_gb=0.08,
    min_ram_gb=2.0,
    conflicts_with=[],
    trigger_rules=[r"\b(whose|speaker|voice) (is this|identification)\b", r"\bverify\b.*\bvoice\b"],
    task_shapes=["speaker_id"],
    notes="ONNX runtime, not llama-server",
)

_add(
    "translate",
    model_path="models/hy-mt3-1.8b-q5_k_m.gguf",
    quant="Q5_K_M",
    size_gb=1.4,
    min_ram_gb=4.0,
    conflicts_with=["html_clean"],
    trigger_rules=[r"\btranslate\b", r"\bin (tamil|telugu|hindi|spanish|french|german)\b"],
    task_shapes=["translate"],
)

_add(
    "citation_rag",
    model_path="models/granite-4.2-8b-q4.gguf",
    quant="Q4_K_M",
    size_gb=5.0,
    min_ram_gb=9.0,
    conflicts_with=["debugger", "html_clean", "knowledge_moe"],
    trigger_rules=[r"\bcite\b", r"\baccording to\b", r"\bsource(s)? for\b", r"\breferences?\b"],
    task_shapes=["research"],
)

_add(
    "html_clean",
    model_path="models/readerlm-v2-1.5b-q5.gguf",
    quant="Q5_K_M",
    size_gb=1.2,
    min_ram_gb=4.0,
    conflicts_with=["extract", "citation_rag", "translate"],
    trigger_rules=[r"<html", r"<div", r"\bboilerplate\b", r"\bclean\b.*\b(markup|html)\b"],
    task_shapes=["html_cleanup"],
)

_add(
    "safety",
    model_path="models/llama-guard-3-1b-q4.gguf",
    quant="Q4_K_M",
    size_gb=0.955,
    min_ram_gb=3.0,
    conflicts_with=[],
    trigger_rules=[r"\bis (this|it) (safe|allowed|legal)\b", r"\bshould i (report|flag)\b"],
    task_shapes=["safety"],
    notes="keep_alive=-1: a guard that has to cold-load is a guard that is skipped",
    keep_alive=_ALWAYS_HOT,
)

_add(
    "agentic",
    model_path="models/graft-1b-agentic-q6.gguf",
    quant="Q6_K",
    size_gb=0.97,
    min_ram_gb=3.0,
    conflicts_with=[],
    trigger_rules=[r"\bthen\b.*\bthen\b", r"\bstep by step\b.*\bdo\b", r"\borchestrate\b"],
    task_shapes=["agentic"],
)

_add(
    "json",
    model_path="models/granite-4.2-3b-q4.gguf",
    quant="Q4_K_M",
    size_gb=2.24,
    min_ram_gb=5.0,
    conflicts_with=["extract"],
    trigger_rules=[r"\bvalid json\b", r"\bjson (output|schema)\b", r"^\s*[\{\[]"],
    task_shapes=["json"],
)

_add(
    "memory_daemon",
    model_path="",  # reuses the Main Brain slot; nothing separate to load
    quant="inherits",
    size_gb=0.0,
    min_ram_gb=0.0,
    conflicts_with=[],
    trigger_rules=[r"\bremember\b", r"\b(memory|recall)\b.*\b(that|this)\b"],
    task_shapes=["memory"],
    notes="no model of its own: runs on the Main Brain slot, so dispatch routes to L4",
    keep_alive=_ALWAYS_HOT,
)

_add(
    "knowledge_moe",
    model_path="models/knowledge-moe-32b-q4.gguf",
    quant="Q4_K_M",
    size_gb=20.0,
    min_ram_gb=24.0,
    conflicts_with=["coder", "math", "csv", "citation_rag"],
    trigger_rules=[r"\bcomprehensive\b.*\boverview\b", r"\bacross (domains|fields)\b"],
    task_shapes=["broad_knowledge"],
    notes="32 GB tier only; on smaller tiers min_ram_gb excludes it by design",
)

# ---------------------------------------------------------------------------
# 9 cognition specialists (promoted from reserved_for_agent_5 -> execution)
#
# All 9 cognition bench modules are implemented with honest graceful fallbacks
# when optional models/libraries (awpredict, z3-solver, apscheduler) are absent.
# Conflicts remain symmetric with the registry-wide conflict invariant.
# ---------------------------------------------------------------------------

_COGNITION: list[tuple[str, str, str, float, float, int, list[str], list[str], list[str], str]] = [
    (
        "world_model",
        "",  # optional 23 MB awpredict JEPA+MLP when installed
        "fp16",
        0.023,
        0.023,
        0,
        ["causal_debate", "meta_orchestrator", "embodied"],
        [r"\bpredict\b.*\bstate\b", r"\bsimulate\b.*\boutcome\b"],
        ["world_prediction"],
        "persistent world state predictor (awpredict if installed, else identity fallback)",
    ),
    (
        "causal_debate",
        "",  # reuses Main Brain weights / debater callables
        "inherits",
        0.0,
        0.0,
        0,
        ["world_model", "tom"],
        [r"\bcounterfactual\b", r"\bcausal\b.*\b(?:claim|debate)\b"],
        ["causal"],
        "counterfactual reasoning (sequential on 8 GB, parallel on 16/32 GB)",
    ),
    (
        "tom",
        "",  # reuses Main Brain weights / ToM backend
        "inherits",
        0.0,
        0.0,
        0,
        ["causal_debate", "narrative"],
        [r"\btheory of mind\b", r"\bknowledge gap\b"],
        ["theory_of_mind"],
        "theory of mind (returns all-None fallback without inventing mental states)",
    ),
    (
        "evolution",
        "",  # pure Python + optional APScheduler (02:00-03:59 window)
        "none",
        0.0,
        0.0,
        0,
        ["meta_orchestrator"],
        [r"\bnightly\b.*\bevolution\b", r"\bself[- ]?improv"],
        ["nightly_evolution"],
        "nightly 2-4 AM self-improvement loop (safety-gated skill proposals)",
    ),
    (
        "planner",
        "",  # pure Python ReAcTree decomposition (celina_pkg.planner.reactree)
        "none",
        0.0,
        0.0,
        0,
        ["meta_orchestrator", "symbolic_verifier"],
        [r"\bdecompose\b", r"\breactree\b"],
        ["multi_step_planning"],
        "long-horizon ReAcTree decomposition planner (pure, non-executing)",
    ),
    (
        "symbolic_verifier",
        "",  # z3-solver if installed, else default-deny regex policy
        "none",
        0.0,
        0.0,
        -1,
        ["planner"],
        [r"\bverify\b.*\bconstraints?\b", r"\bsymbolic\b.*\bcheck\b"],
        ["symbolic_verification"],
        "formal/default-deny safety verifier for high-stakes actions",
    ),
    (
        "embodied",
        "",  # default disabled; requires CELINA_EMBODIED=1 + gui_automation
        "none",
        0.0,
        0.0,
        0,
        ["world_model"],
        [r"\bclick\b.*\bscreen\b", r"\bgui\s+automation\b"],
        ["gui_automation"],
        "sensor/actuator grounding (default disabled behind CELINA_EMBODIED=1)",
    ),
    (
        "meta_orchestrator",
        "",  # uses Main Brain weights + cognition bench modules
        "inherits",
        0.0,
        0.0,
        0,
        ["world_model", "evolution", "planner"],
        [r"\bplan\b", r"\borchestrate\b"],
        ["multi_step_planning"],
        "top-level cognition coordinator above Main Brain and dispatcher",
    ),
    (
        "narrative",
        "",  # uses Main Brain / narrative backend on creative tasks
        "inherits",
        0.0,
        0.0,
        0,
        ["tom"],
        [r"\bwrite\s+a\s+story\b", r"\bnarrative\b"],
        ["creative"],
        "creative narrative crafting (pass-through fallback without model)",
    ),
]

for (
    _cog_name,
    _cog_model,
    _cog_quant,
    _cog_size,
    _cog_ram,
    _cog_ka,
    _cog_conflicts,
    _cog_triggers,
    _cog_shapes,
    _cog_note,
) in _COGNITION:
    _add(
        _cog_name,
        model_path=_cog_model,
        quant=_cog_quant,
        size_gb=_cog_size,
        min_ram_gb=_cog_ram,
        keep_alive=_cog_ka,
        conflicts_with=_cog_conflicts,
        trigger_rules=_cog_triggers,
        task_shapes=_cog_shapes,
        status="execution",
        notes=_cog_note,
    )

del (
    _cog_name,
    _cog_model,
    _cog_quant,
    _cog_size,
    _cog_ram,
    _cog_ka,
    _cog_conflicts,
    _cog_triggers,
    _cog_shapes,
    _cog_note,
)


# Immutable-by-convention snapshot retained as the compatibility fallback.
_HARDCODED_SPECIALISTS = copy.deepcopy(SPECIALISTS)
_DEFAULT_MAIN_BRAIN = {
    tier: {
        "model_path": path,
        "quant": quant,
        "n_ctx": 8192,
        "keep_alive": keep_alive,
        "min_ram_gb": ram,
        "conflicts_with": [],
        "trigger_rules": [],
        "task_shapes": [],
        "status": "execution",
        "enabled": True,
    }
    for tier, path, quant, keep_alive, ram in (
        ("8GB", "models/qwen3.5-9b-q4_k_m.gguf", "Q4_K_M", 0, 8.0),
        ("16GB", "models/qwen3.5-9b-q6_k.gguf", "Q6_K", 600, 16.0),
        ("32GB", "models/qwen3.5-32b-q4_k_m.gguf", "Q4_K_M", -1, 32.0),
    )
}


if yaml is not None:

    class _UniqueLoader(yaml.SafeLoader):
        """Reject duplicate keys instead of silently changing a registry entry."""

    def _construct_mapping(
        loader: _UniqueLoader, node: yaml.MappingNode, deep: bool = False
    ) -> dict:
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in result:
                raise ValueError(f"duplicate registry key: {key!r}")
            result[key] = loader.construct_object(value_node, deep=deep)
        return result

    _UniqueLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
    )


def _validate_entries(entries: Any, defaults: dict, *, specialists: bool) -> None:
    if not isinstance(entries, dict) or set(entries) != set(defaults):
        raise ValueError("registry must contain exactly the known entries")
    for name, entry in entries.items():
        if not isinstance(entry, dict) or set(entry) != set(defaults[name]):
            raise ValueError(f"invalid fields for {name}")
        for key in ("model_path", "quant", "status"):
            if not isinstance(entry[key], str):
                raise ValueError(f"{name}.{key} must be a string")
        if specialists and (entry["name"] != name or not isinstance(entry["notes"], str)):
            raise ValueError(f"invalid name or notes for {name}")
        for key in ("n_ctx", "keep_alive"):
            if type(entry[key]) is not int or (key == "n_ctx" and entry[key] <= 0):
                raise ValueError(f"invalid {name}.{key}")
        for key in ("min_ram_gb", "size_gb") if specialists else ("min_ram_gb",):
            if type(entry[key]) not in (int, float) or not 0 <= entry[key] < 100000:
                raise ValueError(f"invalid {name}.{key}")
        if type(entry["enabled"]) is not bool:
            raise ValueError(f"{name}.enabled must be a boolean")
        for key in ("conflicts_with", "trigger_rules", "task_shapes"):
            if not isinstance(entry[key], list) or not all(isinstance(v, str) for v in entry[key]):
                raise ValueError(f"invalid {name}.{key}")
        if entry["status"] not in ("execution", "reserved_for_agent_5"):
            raise ValueError(f"invalid {name}.status")
    for name, entry in entries.items():
        for other in entry["conflicts_with"]:
            if (
                other == name
                or other not in entries
                or name not in entries[other]["conflicts_with"]
            ):
                raise ValueError(f"asymmetric or invalid conflict: {name} -> {other}")


def _read_document() -> dict:
    if yaml is None:
        raise RuntimeError("PyYAML is not installed")
    with REGISTRY_PATH.open(encoding="utf-8") as stream:
        loader = _UniqueLoader(stream)
        try:
            doc = loader.get_single_data()
        finally:
            loader.dispose()
    if not isinstance(doc, dict) or set(doc) != {"specialists", "main_brain"}:
        raise ValueError("registry requires specialists and main_brain sections")
    _validate_entries(doc["specialists"], _HARDCODED_SPECIALISTS, specialists=True)
    _validate_entries(doc["main_brain"], _DEFAULT_MAIN_BRAIN, specialists=False)
    return doc


def reload_registry() -> dict[str, dict[str, Any]]:
    """Return a fresh validated snapshot; never mutate the active registry."""
    if yaml is None:
        log.warning("PyYAML unavailable, using hardcoded specialist registry")
        log.info("Specialist registry: using hardcoded defaults")
        return copy.deepcopy(_HARDCODED_SPECIALISTS)
    try:
        result = _read_document()["specialists"]
    except FileNotFoundError:
        log.info("Specialist registry: using hardcoded defaults (YAML missing)")
        return copy.deepcopy(_HARDCODED_SPECIALISTS)
    except (OSError, yaml.YAMLError, ValueError, TypeError) as exc:
        log.warning("Invalid specialist registry, using hardcoded defaults: %s", exc)
        log.info("Specialist registry: using hardcoded defaults")
        return copy.deepcopy(_HARDCODED_SPECIALISTS)
    log.info("Specialist registry: using YAML from %s", REGISTRY_PATH)
    return result


def save_registry(data: dict[str, dict[str, Any]]) -> None:
    """Atomically save a specialist snapshot without changing the active one.

    Preserve valid main-brain configuration. Refuse malformed existing files
    rather than overwriting another section with defaults.
    """
    if yaml is None:
        raise RuntimeError("PyYAML is required to save the registry")
    _validate_entries(data, _HARDCODED_SPECIALISTS, specialists=True)
    try:
        document = _read_document()
    except FileNotFoundError:
        document = {"main_brain": copy.deepcopy(_DEFAULT_MAIN_BRAIN)}
    document["specialists"] = copy.deepcopy(data)
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=REGISTRY_PATH.parent,
            prefix=".models-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_name = stream.name
            yaml.safe_dump(document, stream, sort_keys=False, allow_unicode=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, REGISTRY_PATH)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


SPECIALISTS = reload_registry()


# ---------------------------------------------------------------------------
# Lookup helpers (pure; no I/O)
# ---------------------------------------------------------------------------

EXECUTION_STATUS = "execution"
RESERVED_STATUS = "reserved_for_agent_5"


def by_status(status: str) -> list[dict[str, Any]]:
    """All entries with the given status, in registry order."""
    return [s for s in SPECIALISTS.values() if s["status"] == status]


def execution_specialists() -> list[dict[str, Any]]:
    return [s for s in by_status(EXECUTION_STATUS) if s.get("enabled", True)]


def cognition_stubs() -> list[dict[str, Any]]:
    return by_status(RESERVED_STATUS)


def get(name: str) -> dict[str, Any] | None:
    """One entry by name, or None. Never raises on an unknown name."""
    return SPECIALISTS.get(name)


def candidates_for(task_shape: str, user_input: str) -> list[dict[str, Any]]:
    """Execution specialists whose task_shapes or trigger_rules match.

    Trigger rules are authored as the registry's own vocabulary, so a malformed
    pattern is a registry bug, not a user error -- it is skipped with a warning
    rather than raising into the request path.
    """
    import re

    matches: list[dict[str, Any]] = []
    text = user_input or ""
    for entry in execution_specialists():
        if task_shape and task_shape in entry["task_shapes"]:
            matches.append(entry)
            continue
        for pattern in entry["trigger_rules"]:
            try:
                if re.search(pattern, text, re.IGNORECASE):
                    matches.append(entry)
                    break
            except re.error:
                continue
    return matches


def symmetric_conflict_violations() -> list[str]:
    """Return human-readable descriptions of asymmetric conflicts.

    Empty list means the registry is consistent. Exposed as a function (rather
    than only asserted in a test) so a CI gate can check it without importing
    the test suite.
    """
    problems: list[str] = []
    for name, entry in SPECIALISTS.items():
        for other in entry["conflicts_with"]:
            counterpart = SPECIALISTS.get(other)
            if counterpart is None:
                problems.append(f"{name}.conflicts_with names unknown specialist {other!r}")
            elif name not in counterpart["conflicts_with"]:
                problems.append(
                    f"{name} conflicts with {other}, but {other}.conflicts_with "
                    f"does not list {name}"
                )
    return problems
