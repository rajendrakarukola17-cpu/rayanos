"""Agent 4: briefing.build() shape, evidence budget, and the raw-only rule."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import briefing  # noqa: E402


EXPECTED_KEYS = {
    "user_input",
    "intent",
    "task_shape",
    "confidence",
    "escalation_reason",
    "language",
    "user_emotion",
    "entities",
    "evidence",
    "prefetched_tool_results",
    "draft_plan_skeleton",
    "draft_answer_unverified",
    "constraints",
    "available_ram_gb",
    "specialist_hint",
}


def _build(**overrides):
    kwargs = {
        "user_input": "debug my python error",
        "route_result": {"intent": "coder", "task_shape": "coding", "confidence": 0.95},
        "gear05_response": None,
        "tool_prefetch": {},
        "available_ram_gb": 16.0,
        "evidence": [],
    }
    kwargs.update(overrides)
    return briefing.build(**kwargs)


class _Resp:
    """Minimal stand-in for gear05.Response."""

    def __init__(self, text="", error=None, metadata=None, emotion=None):
        self.text = text
        self.error = error
        self.metadata = metadata or {}
        self.emotion = emotion


# -- shape -------------------------------------------------------------------


def test_briefing_has_exactly_the_fifteen_keys():
    """The gate: 15 keys, no extras, no omissions."""
    assert len(EXPECTED_KEYS) == 15
    assert set(_build()) == EXPECTED_KEYS


def test_briefing_keys_constant_matches_documented_shape():
    assert briefing.BRIEFING_KEYS == EXPECTED_KEYS


def test_user_input_reaches_the_main_brain():
    """Regression: build() once accepted user_input and silently dropped it.

    The Main Brain then received every derived fact about the request and not
    the request itself, which reads as a confident answer to the wrong question.
    """
    out = briefing.build("how do I reset my password?", {}, None, {}, 8.0)
    assert out["user_input"] == "how do I reset my password?"


def test_user_input_is_coerced_to_str_never_none():
    assert briefing.build(None, {}, None, {}, 8.0)["user_input"] == ""


def test_build_returns_no_extra_keys_when_inputs_are_rich():
    """Extra inputs must not leak extra keys -- the shape is fixed, not elastic."""
    out = briefing.build(
        "text",
        {
            "intent": "coder",
            "task_shape": "coding",
            "confidence": 0.9,
            "entities": {"file": "a.py"},
            "constraints": ["no sudo"],
            "unexpected_upstream_key": "must not appear",
        },
        _Resp(text="draft", metadata={"plan_skeleton": ["a", "b"], "extra": 1}),
        {"calendar_read": {"events": []}},
        8.0,
        evidence=[{"text": "chunk", "score": 0.9}],
    )
    assert set(out) == EXPECTED_KEYS


def test_missing_route_keys_are_defaulted_not_absent():
    out = briefing.build("hi", {}, None, {}, 8.0)
    assert set(out) == EXPECTED_KEYS
    assert out["task_shape"] == "general"
    assert out["confidence"] == 0.0


def test_briefing_is_json_serialisable():
    """It is serialised into a prompt, so a non-JSON value would break assembly."""
    import json

    json.dumps(_build(), sort_keys=True)


# -- the draft is a hypothesis, not an answer --------------------------------


def test_draft_answer_is_named_unverified():
    """The key name is the safeguard; assert it, not just its presence."""
    assert "draft_answer_unverified" in _build()
    assert "answer" not in _build()


def test_draft_carries_the_gear05_text_verbatim():
    out = _build(gear05_response=_Resp(text="maybe it is a typo"))
    assert out["draft_answer_unverified"] == "maybe it is a typo"


def test_draft_is_empty_string_not_none_when_worker_failed():
    """A None would serialise as `null` and read to the model as "no field"."""
    out = _build(gear05_response=_Resp(text="", error="model_unavailable"))
    assert out["draft_answer_unverified"] == ""


# -- evidence must be raw ----------------------------------------------------


@pytest.mark.parametrize("key", ["summary", "abstract", "gist", "digest", "tldr", "SUMMARY"])
def test_summarised_evidence_is_rejected(key):
    with pytest.raises(ValueError, match="summarised"):
        _build(evidence=[{"text": "raw", key: "a pre-digested version"}])


def test_raw_evidence_is_accepted():
    out = _build(evidence=[{"text": "the raw chunk", "score": 0.5}])
    assert out["evidence"] == [{"text": "the raw chunk", "score": 0.5}]


def test_non_dict_evidence_chunk_is_rejected():
    with pytest.raises(ValueError, match="not a dict"):
        _build(evidence=["a bare string"])


# -- evidence budget ---------------------------------------------------------


def test_evidence_is_capped_at_five_chunks():
    chunks = [{"text": "x" * 40, "score": 1.0 - i / 100} for i in range(20)]
    out = _build(evidence=chunks)
    assert len(out["evidence"]) == 5


def test_evidence_keeps_highest_scores_not_first_five():
    """Relevance must decide, not insertion order."""
    chunks = [{"text": "low", "score": 0.1}] * 5 + [{"text": "high", "score": 0.99}]
    out = _build(evidence=chunks)
    assert "high" in [c["text"] for c in out["evidence"]]


def test_evidence_respects_token_budget():
    """4000 tokens at ~4 chars/token: 5 x 4000 chars would be 5000 tokens."""
    chunks = [{"text": "y" * 4000, "score": 0.9} for _ in range(5)]
    out = _build(evidence=chunks)
    approx = sum(len(c["text"]) // 4 for c in out["evidence"])
    assert approx <= 4000
    assert len(out["evidence"]) < 5


def test_evidence_is_trimmed_not_truncated():
    """Chunks are kept whole; half a sentence is worse than none."""
    chunks = [{"text": "z" * 4000, "score": 0.9} for _ in range(5)]
    out = _build(evidence=chunks)
    for chunk in out["evidence"]:
        assert len(chunk["text"]) == 4000


def test_single_oversized_chunk_is_still_kept():
    """Dropping the only relevant document would fail the task outright."""
    out = _build(evidence=[{"text": "w" * 40_000, "score": 0.9}])
    assert len(out["evidence"]) == 1


def test_evidence_does_not_trim_to_two():
    """The brief forbids over-trimming: 5 short chunks must all survive."""
    chunks = [{"text": "short", "score": 0.9} for _ in range(5)]
    out = _build(evidence=chunks)
    assert len(out["evidence"]) == 5


def test_evidence_order_is_deterministic_for_ties():
    """Stable sort: equal scores keep caller order, so runs are reproducible."""
    chunks = [{"text": f"c{i}", "score": 0.5} for i in range(5)]
    first = [c["text"] for c in _build(evidence=chunks)["evidence"]]
    second = [c["text"] for c in _build(evidence=list(chunks))["evidence"]]
    assert first == second == ["c0", "c1", "c2", "c3", "c4"]


# -- prefetch must be read-only ---------------------------------------------


@pytest.mark.parametrize(
    "tool",
    ["send_email", "delete_file", "book_flight", "purchase_item", "post_message",
     "write_file", "transfer_money", "pay_invoice", "schedule_meeting"],
)
def test_write_tools_are_rejected(tool):
    with pytest.raises(ValueError, match="write tool in prefetch"):
        _build(tool_prefetch={tool: {"ok": True}})


def test_unknown_tool_is_rejected_even_without_a_write_verb():
    """Allowlist, not blocklist: a new write tool must not slip through."""
    with pytest.raises(ValueError, match="not on the read-only allowlist"):
        _build(tool_prefetch={"mystery_tool": {}})


@pytest.mark.parametrize("tool", ["calendar_read", "status_check", "web_fetch"])
def test_allowlisted_read_tools_are_accepted(tool):
    out = _build(tool_prefetch={tool: {"result": 1}})
    assert out["prefetched_tool_results"] == {tool: {"result": 1}}


def test_non_dict_prefetch_is_rejected():
    with pytest.raises(ValueError, match="must be a dict"):
        _build(tool_prefetch=["send_email"])


# -- escalation reason -------------------------------------------------------


def test_multi_step_beats_low_confidence():
    """Planning is the reason that changes the Main Brain's job, so it wins."""
    out = _build(route_result={
        "task_shape": "multi_step_planning", "confidence": 0.1,
    })
    assert out["escalation_reason"] == "multi_step_planning"


def test_low_confidence_is_reported_below_threshold():
    out = _build(route_result={"task_shape": "chat", "confidence": 0.2})
    assert out["escalation_reason"] == "low_confidence"


def test_validation_failure_from_worker_is_reported():
    out = _build(
        route_result={"task_shape": "chat", "confidence": 0.9},
        gear05_response=_Resp(error="validation_failed"),
    )
    assert out["escalation_reason"] == "validation_failed"


def test_high_confidence_unknown_failure_is_specialist_requested():
    out = _build(
        route_result={"task_shape": "chat", "confidence": 0.9},
        gear05_response=_Resp(error="model_unavailable"),
    )
    assert out["escalation_reason"] == "specialist_requested"


def test_every_reason_is_in_the_declared_vocabulary():
    cases = [
        ({"task_shape": "planning"}, None),
        ({"task_shape": "chat", "confidence": 0.1}, None),
        ({"task_shape": "chat", "confidence": 0.9}, _Resp(error="validation_failed")),
        ({"task_shape": "chat", "confidence": 0.9}, None),
    ]
    for route, resp in cases:
        out = _build(route_result=route, gear05_response=resp)
        assert out["escalation_reason"] in briefing.ESCALATION_REASONS


# -- smaller fields ----------------------------------------------------------


def test_language_comes_from_route_result_not_a_guess():
    out = _build(route_result={"task_shape": "chat", "language": "te"})
    assert out["language"] == "te"


def test_language_defaults_to_en():
    assert _build()["language"] == "en"


def test_emotion_is_carried_from_the_sensing_layer():
    out = _build(gear05_response=_Resp(emotion="frustrated"))
    assert out["user_emotion"] == "frustrated"


def test_available_ram_is_a_float():
    assert isinstance(_build(available_ram_gb=12)["available_ram_gb"], float)


def test_plan_skeleton_is_copied_not_aliased():
    """Mutating the briefing must not corrupt the worker's metadata."""
    meta = {"plan_skeleton": ["step"]}
    out = _build(gear05_response=_Resp(metadata=meta))
    out["draft_plan_skeleton"].append("injected")
    assert meta["plan_skeleton"] == ["step"]
