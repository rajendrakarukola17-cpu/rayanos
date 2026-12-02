"""Structured briefing: the contract between the fast worker and the Main Brain.

Gear 0.5 is cheap and fast, and it is allowed to be wrong. When it cannot
answer, the router does not simply fall back to a bigger model with the raw
user text -- that throws away everything Gear 0 and Gear 0.5 already paid for.
Instead this module packages the whole failed attempt into one dict the Main
Brain can reason over: what was asked, what was already retrieved, what was
already tried, and how much RAM there is to do it in.

Design rules, each enforced by its own guard rather than by convention:

* **Evidence is raw.** A small model summarising chunks before the Main Brain
  sees them silently drops exactly the facts the answer depends on, and it
  does so invisibly -- the summary reads fluently. `_assert_evidence_raw`
  refuses any chunk that looks pre-digested.
* **Only reads are prefetched.** Pre-executing a write ("send the email",
  "book the flight") and then handing the result to a model that decides the
  task was already done is how an assistant takes an action the user never
  approved. `_assert_read_only` refuses those keys outright.
* **The draft is a hypothesis.** `draft_answer_unverified` is named that way
  on purpose, so no caller can mistake it for a conclusion.
* **Evidence is budgeted, never truncated.** `_trim_evidence` drops whole
  chunks from the bottom of a score-sorted list; it does not cut a chunk in
  half, because half a sentence is worse than no sentence.
"""

from __future__ import annotations

from typing import Any

# Chunk keys that mean "someone already summarised this". Any one of them
# makes the briefing's evidence untrustworthy, so the whole build fails.
_SUMMARY_KEYS = frozenset({"summary", "abstract", "gist", "digest", "tldr"})

# Read-only tool names prefetch is allowed to contain. An allowlist, not a
# blocklist: a blocklist would let the next new write-tool through by default,
# and the failure mode here is a side effect the user never approved.
READ_ONLY_TOOLS = frozenset(
    {
        "calendar_read",
        "status_check",
        "file_list",
        "file_stat",
        "web_fetch",
        "web_search",
    }
)

# Write verbs. Kept as an explicit list (in addition to the allowlist above)
# so the error message can say *why* a key was rejected -- callers get
# "write tool in prefetch: send_email" rather than "unknown key".
_WRITE_VERBS = (
    "send",
    "delete",
    "book",
    "purchase",
    "post",
    "write",
    "transfer",
    "pay",
    "schedule_",
)

ESCALATION_REASONS = (
    "low_confidence",
    "multi_step_planning",
    "validation_failed",
    "specialist_requested",
)

# Task shapes that mean "the plan is the deliverable", so Gear 0.5 drafting a
# short answer is the wrong shape and the Main Brain must plan instead.
_MULTI_STEP_SHAPES = frozenset({"multi_step_planning", "planning", "research"})

DEFAULT_MAX_TOKENS = 4000

# Evidence is measured in tokens by approximation, not by tokeniser. Loading a
# real tokeniser for the budget would put a model dependency in the path whose
# whole purpose is to be dependency-free and cheap. Four characters per token
# is the usual English approximation; it errs high for code, which is the safe
# direction (it trims sooner, rather than overrunning the Main Brain's context).
_CHARS_PER_TOKEN = 4

_TOP_N_EVIDENCE = 5


def _approx_tokens(text: str) -> int:
    """Approximate token count for budget accounting. See `_CHARS_PER_TOKEN`."""
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def _assert_evidence_raw(evidence: list[dict]) -> None:
    """Refuse pre-summarised evidence.

    The Main Brain's whole job is to judge raw material. A summary hides what
    was dropped, and because it reads well there is no signal that anything is
    missing. Raising is the only safe behaviour: silently using the summary
    produces confident answers built on someone else's compression decisions.
    """
    for idx, chunk in enumerate(evidence):
        if not isinstance(chunk, dict):
            raise ValueError(f"evidence[{idx}] is not a dict: {type(chunk).__name__}")
        lowered = {str(k).lower() for k in chunk}
        offending = lowered & _SUMMARY_KEYS
        if offending:
            raise ValueError(
                f"evidence[{idx}] is summarised, not raw (found {sorted(offending)}); "
                "the Main Brain needs the original chunk text"
            )


def _assert_read_only(prefetched: dict) -> None:
    """Refuse any prefetched tool result that is not a read.

    Two checks, deliberately overlapping: a key must be on the read-only
    allowlist, and it must not begin with a write verb. The allowlist is what
    protects against a *new* tool nobody thought to block; the verb check is
    what makes the rejection legible.
    """
    if not isinstance(prefetched, dict):
        raise ValueError(f"prefetched_tool_results must be a dict, got {type(prefetched).__name__}")
    for key in prefetched:
        lowered = str(key).lower()
        for verb in _WRITE_VERBS:
            if lowered.startswith(verb):
                raise ValueError(
                    f"write tool in prefetch: {key!r} (starts with {verb!r}); "
                    "only read-only tools may be prefetched"
                )
        if lowered not in READ_ONLY_TOOLS:
            raise ValueError(
                f"tool {key!r} is not on the read-only allowlist "
                f"{sorted(READ_ONLY_TOOLS)}"
            )


def _trim_evidence(evidence: list[dict], max_tokens: int = DEFAULT_MAX_TOKENS) -> list[dict]:
    """Top-N chunks by score, within a token budget, chunks kept whole.

    Sorted descending by ``score`` so the most relevant evidence survives.
    A chunk is either included in full or left out; a single chunk larger than
    the whole budget is still included, because returning nothing when the one
    relevant document is long would fail the task outright.

    Deterministic for equal scores: ``sorted`` is stable, so the caller's order
    is preserved among ties rather than depending on dict iteration order.
    """
    if max_tokens <= 0:
        return []
    ordered = sorted(
        (c for c in evidence if isinstance(c, dict)),
        key=lambda c: float(c.get("score", 0.0) or 0.0),
        reverse=True,
    )
    kept: list[dict] = []
    used = 0
    for chunk in ordered:
        if len(kept) >= _TOP_N_EVIDENCE:
            break
        cost = _approx_tokens(str(chunk.get("text", "")))
        if kept and used + cost > max_tokens:
            # Budget exhausted: stop rather than emit a partial tail. The
            # `kept and` guard is what lets an oversized first chunk through.
            break
        kept.append(chunk)
        used += cost
    return kept


def _escalation_reason(route_result: dict, gear05_response: Any | None) -> str:
    """Map (Gear 0 result, Gear 0.5 outcome) to exactly one reason, deterministically.

    Order matters and is asserted by tests. Planning beats confidence: a
    multi-step task at high confidence still needs the Main Brain to plan, so
    reporting "low_confidence" there would misdirect the operator.
    """
    shape = str(route_result.get("task_shape", "") or "")
    if shape in _MULTI_STEP_SHAPES:
        return "multi_step_planning"

    if gear05_response is not None:
        error = getattr(gear05_response, "error", None)
        if error == "validation_failed":
            return "validation_failed"

    try:
        confidence = float(route_result.get("confidence", 0.0) or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < 0.5:  # noqa: PLR2004 - matches Gear 0.5's CONFIDENCE_THRESHOLD band
        return "low_confidence"

    # Everything above is normalised away by now: a worker that failed for a
    # validation reason already returned, and a low-confidence route already
    # returned. What remains is a trustworthy route whose worker just could not
    # serve it -- which is precisely "this needs a specialist".
    return "specialist_requested"


def _detect_language(route_result: dict, gear05_response: Any | None) -> str:
    """Language tag, defaulting to 'en'.

    Read from whatever the upstream stages already decided (the ASR records a
    language; the route result may carry one). Never inferred from the text
    here -- a one-word Telugu query is indistinguishable from transliteration,
    and guessing wrong makes the Main Brain answer in the wrong language.
    """
    for source in (route_result, getattr(gear05_response, "metadata", None) or {}):
        if isinstance(source, dict):
            lang = source.get("language")
            if isinstance(lang, str) and lang:
                return lang
    return "en"


def _specialist_hint(route_result: dict, user_input: str) -> str | None:
    """Optional nudge from the routing stage; not a decision.

    The registry makes the actual choice in `dispatch`. This is only a hint
    because Gear 0's `intent` is a candidate label ("coder", "math"), which is
    a strong signal but not a validated specialist name.
    """
    intent = route_result.get("intent")
    return str(intent) if isinstance(intent, str) and intent else None


def build(
    user_input: str,
    route_result: dict,
    gear05_response: Any | None,
    tool_prefetch: dict,
    available_ram_gb: float,
    evidence: list[dict] | None = None,
) -> dict:
    """Package a failed Gear 0.5 attempt into the Main Brain's briefing dict.

    Returns exactly the keys listed in `BRIEFING_KEYS`, in that set. Callers
    may rely on the shape: `test_briefing_shape.py` asserts it key-for-key, so
    adding a key is a deliberate, tested act rather than a drive-by.

    Raises `ValueError` when the inputs would produce a briefing the Main
    Brain must not receive (summarised evidence, write tools in prefetch).
    """
    raw_evidence = list(evidence or [])
    _assert_evidence_raw(raw_evidence)
    _assert_read_only(tool_prefetch)

    briefing = {
        # The user's own words. Without this the Main Brain receives every
        # *derived* fact about the request and not the request itself, which is
        # how a briefing turns into a confident answer to the wrong question.
        "user_input": str(user_input or ""),
        "intent": str(route_result.get("intent", "") or ""),
        "task_shape": str(route_result.get("task_shape", "general") or "general"),
        "confidence": float(route_result.get("confidence", 0.0) or 0.0),
        "escalation_reason": _escalation_reason(route_result, gear05_response),
        "language": _detect_language(route_result, gear05_response),
        "user_emotion": getattr(gear05_response, "emotion", None),
        "entities": dict(route_result.get("entities") or {}),
        "evidence": _trim_evidence(raw_evidence),
        "prefetched_tool_results": dict(tool_prefetch),
        "draft_plan_skeleton": list(
            (getattr(gear05_response, "metadata", None) or {}).get("plan_skeleton") or []
        ),
        "draft_answer_unverified": str(getattr(gear05_response, "text", "") or ""),
        "constraints": list(route_result.get("constraints") or []),
        "available_ram_gb": float(available_ram_gb),
        "specialist_hint": _specialist_hint(route_result, user_input)
        if route_result.get("intent") != "chat"
        else None,
    }
    return briefing


# The exact, complete key set of a briefing. Exported so tests and downstream
# code assert against one definition instead of repeating a literal list.
BRIEFING_KEYS = frozenset(
    {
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
)
