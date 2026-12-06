"""Escalation router: decides *who* answers, and enforces the 8 GB sleep rule.

This is the only module in the escalation path that can damage the user's
machine, so it is written to fail toward the Main Brain at every branch. The
Main Brain is already resident or can be made so; a wrong specialist load on a
small machine means the OOM killer arrives mid-answer and takes the assistant
with it.

The 8 GB rule
-------------
A specialist only fits beside the Main Brain on a machine that has room for
both. Elsewhere the Main Brain must be evicted first, and that eviction costs
the conversation context the Main Brain was holding. So the order is always:

    sleep(main) -> load(specialist) -> run -> unload(specialist) -> wake(main)

and it is only taken when all of the following hold:

  1. the model file exists and is not a placeholder;
  2. ``available_ram_gb >= specialist.min_ram_gb`` -- after the sleep, because
     a sleeping Main Brain has already released its memory;
  3. the conflict check allows it.

When (2) fails **and** sleeping to reclaim RAM would lose multi-turn context,
the answer is not "sleep anyway". It is: log ``insufficient_ram``, do not load
anything, and fall back to the Main Brain, which can at least answer with the
context it still holds. Trading a correct-but-slower answer for a machine
that swaps is not a trade worth making.

Every branch returns a `DispatchResult`; nothing here raises into the router.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import llama_server, specialist_registry
from .gear05 import Response
from .main_brain import MainBrain, _extract_text

log = logging.getLogger(__name__)

# Size floors are per-format because the two families are not interchangeable.
# A GGUF under 50 MB is a truncated download or a placeholder; a real quantised
# executor is never that small. ONNX executors legitimately *are* small --
# yolov11-nano is 6.4 MB and speechbrain-ecapa 85 MB -- so the old flat 100 MB
# floor made both permanently unreachable (#107). 1 MB still rejects a Git LFS
# pointer (~130 B), a zero-byte file, and a truncated header.
#
# The LFS pointer check is the real guard for both: `_is_git_lfs_pointer` reads
# the magic line, which is exact, where a size floor is only a heuristic.
_MIN_MODEL_BYTES_BY_SUFFIX: dict[str, int] = {
    ".gguf": 50 * 1024 * 1024,
    ".onnx": 1 * 1024 * 1024,
}
# Fallback for an entry whose filename has no recognised suffix. Kept at the old
# value so an unknown format is held to the stricter bar, not waved through.
_MIN_MODEL_BYTES = 50 * 1024 * 1024


def _min_model_bytes(model_path: str) -> int:
    """Size floor for a model filename, decided by its suffix."""
    suffix = Path(model_path).suffix.lower()
    return _MIN_MODEL_BYTES_BY_SUFFIX.get(suffix, _MIN_MODEL_BYTES)


def _is_onnx(model_path: str) -> bool:
    """True for an ONNX executor, which no GGUF runtime can load.

    yolo and biometric are ONNX by design -- the registry says so in their
    own `notes`. The bug was not that they are ONNX; it was that dispatch
    measured them with a GGUF-shaped rule and then handed them to
    `LlamaServer`, which only speaks GGUF.
    """
    return Path(model_path).suffix.lower() == ".onnx"


# Reasons recorded in `DispatchResult.reason`. Treated as a closed vocabulary
# so telemetry stays groupable; a test asserts every reachable branch's string
# appears in this tuple.
REASON_OK = "specialist_ok"
REASON_NO_CANDIDATE = "no_candidate"
REASON_MODEL_ABSENT = "model_absent"
REASON_MODEL_TOO_SMALL = "model_too_small"
REASON_INSUFFICIENT_RAM = "insufficient_ram"
REASON_CONFLICT = "conflict"
REASON_SPECIALIST_FAILED = "specialist_failed"
# An ONNX executor has no GGUF runtime. Distinct from specialist_failed so
# telemetry separates "we cannot run this format yet" from "it ran and broke".
REASON_UNSUPPORTED_RUNTIME = "unsupported_runtime"
REASON_CLEANUP_FAILED = "specialist_cleanup_failed"
REASON_RESERVED = "reserved_for_agent_5"

REASONS = (
    REASON_OK,
    REASON_NO_CANDIDATE,
    REASON_MODEL_ABSENT,
    REASON_MODEL_TOO_SMALL,
    REASON_INSUFFICIENT_RAM,
    REASON_CONFLICT,
    REASON_SPECIALIST_FAILED,
    REASON_UNSUPPORTED_RUNTIME,
    REASON_CLEANUP_FAILED,
    REASON_RESERVED,
)


@dataclass
class DispatchResult:
    """What dispatch decided, and the honest reason why.

    `response` is present only on the success path. `loaded` and `slept`
    record the lifecycle actions actually taken, so a test (or an operator
    reading a log) can verify the ordering without trusting a comment.
    """

    responded: bool
    reason: str
    response: Response | None = None
    specialist: str | None = None
    loaded: bool = False
    slept_main_brain: bool = False
    actions: list[str] = field(default_factory=list)
    can_retry_main_brain: bool = True


def _resolve_model(model_path: str, *, root: Path | None = None) -> tuple[Path | None, str]:
    """Whether the model file is loadable, and if not, why not.

    Returns a reason rather than a bare bool so the caller can distinguish
    "never downloaded" from "half-downloaded", which are different operator
    problems with different fixes.
    """
    if not model_path:
        return None, "no_model_path"
    why = "absent"
    floor = _min_model_bytes(model_path)
    for candidate in llama_server.model_candidates(model_path, root):
        try:
            if candidate.is_file():
                if llama_server.is_lfs_pointer(candidate):
                    why = "lfs_pointer"
                    continue
                size = candidate.stat().st_size
                if size < floor:
                    why = f"too_small({size}B/{floor}B for {candidate.suffix or 'no suffix'})"
                    continue
                if candidate.suffix.lower() == ".onnx":
                    try:
                        with candidate.open("rb") as fh:
                            if fh.read(1) != b"\x08":
                                why = "invalid_format(onnx)"
                                continue
                    except OSError:
                        continue
                return candidate.resolve(), "present"
        except OSError:
            continue
    return None, why


def _model_exists(model_path: str, *, root: Path | None = None) -> tuple[bool, str]:
    path, reason = _resolve_model(model_path, root=root)
    return path is not None, reason


def select_specialist(
    briefing: dict,
    candidates: list[dict] | None = None,
) -> dict | None:
    """Pick the best execution specialist for a briefing, or None.

    Scoring is intentionally simple and explainable: a task-shape match beats a
    trigger-rule match, two matches beat one, and ties break on lower RAM so
    the smaller model wins. "Lower RAM" rather than "higher quality" because
    dispatch's scarce resource is memory, not quality -- the Main Brain remains
    the quality baseline.

    Never picks a `reserved_for_agent_5` entry: those have no model and no
    triggers, and selecting one would mean dispatching to nothing.
    """
    shape = str(briefing.get("task_shape", ""))
    user_input = str(briefing.get("intent", ""))

    pool = (
        candidates
        if candidates is not None
        else [
            s
            for s in specialist_registry.execution_specialists()
            if s["model_path"]  # memory_daemon reuses the Main Brain slot
        ]
    )

    import re

    scored: list[tuple[int, float, dict]] = []
    for entry in pool:
        if entry.get("status") != specialist_registry.EXECUTION_STATUS:
            continue
        score = 0
        if shape and shape in entry.get("task_shapes", []):
            score += 2
        for pattern in entry.get("trigger_rules", []):
            try:
                if re.search(pattern, user_input, re.IGNORECASE):
                    score += 1
                    break
            except re.error:
                continue
        if score:
            # Sort key: higher score first, then lower RAM. Negated RAM so a
            # single ascending sort expresses "best, then smallest".
            scored.append((-score, float(entry.get("min_ram_gb", 0.0)), entry))

    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]))
    return scored[0][2]


def _conflicts_with_loaded(specialist: dict, loaded: list[str]) -> str | None:
    """First loaded specialist that conflicts, or None."""
    for other in loaded:
        if other in specialist.get("conflicts_with", []):
            return other
    return None


def dispatch(
    briefing: dict,
    main_brain: MainBrain,
    *,
    available_ram_gb: float,
    multi_turn: bool = False,
    loaded_specialists: list[str] | None = None,
    runner: Any | None = None,
    models_root: Path | None = None,
    candidates: list[dict] | None = None,
    measure_available_ram: Callable[[], float] | None = None,
) -> DispatchResult:
    """Route a briefing to a specialist, or fall back to the Main Brain.

    Parameters that exist for testing are keyword-only and defaulted:
    `runner` replaces the real model call, `models_root` replaces the repo
    root, `loaded_specialists` replaces the (absent) process-wide registry.

    `candidates` overrides the registry lookup -- for tests, and for a future
    caller that has already narrowed the field.
    Production callers can supply `measure_available_ram` to confirm the
    OS actually has enough memory after the Main Brain reports sleeping.

    `multi_turn` is the caller's assertion that this conversation has context
    the Main Brain is holding. It is what makes the insufficient-RAM branch
    safe: with context at stake, evicting the Main Brain is a real loss, so
    the code refuses to do it rather than doing it and hoping.
    """
    loaded = list(loaded_specialists or [])
    actions: list[str] = []

    # NEW-08: re-evaluate the Main Brain's RAM tier BEFORE any RAM arithmetic
    # below, so the footprint estimate and the is_loaded() check reflect the
    # host's current RAM, never a tier detected at process start. getattr
    # guard: test doubles may not implement refresh_tier().
    refresh = getattr(main_brain, "refresh_tier", None)
    if callable(refresh):
        try:
            refresh()
        except Exception as exc:  # noqa: BLE001 - a tier refresh must not block dispatch
            log.warning("dispatch: tier refresh failed: %s", exc)

    specialist = select_specialist(briefing, candidates)
    if specialist is None:
        actions.append("no_candidate")
        return DispatchResult(responded=False, reason=REASON_NO_CANDIDATE, actions=actions)

    name = specialist["name"]
    min_ram = float(specialist.get("min_ram_gb", 0.0))

    # 1. Is the model actually there? Checked before any RAM arithmetic:
    #    there is no point evicting the Main Brain for a file that is absent,
    #    and doing so would lose context for nothing.
    model_file, why = _resolve_model(specialist.get("model_path", ""), root=models_root)
    if model_file is None:
        actions.append(f"model_check:{why}")
        # "too_small" is the only diagnostic that means "the file is here but
        # wrong"; absent and lfs_pointer both mean "no usable weights", and the
        # `model_check:` action carries which one for the operator.
        reason = REASON_MODEL_TOO_SMALL if why.startswith("too_small") else REASON_MODEL_ABSENT
        log.info("dispatch: %s unavailable (%s)", name, why)
        return DispatchResult(responded=False, reason=reason, specialist=name, actions=actions)
    if runner is None and model_file.suffix.lower() != ".gguf":
        actions.append("unsupported_model_format")
        return DispatchResult(
            responded=False, reason=REASON_UNSUPPORTED_RUNTIME, specialist=name, actions=actions
        )

    # 2. Conflicts with something already resident.
    conflict = _conflicts_with_loaded(specialist, loaded)
    if conflict is not None:
        actions.append(f"conflict:{conflict}")
        log.info("dispatch: %s conflicts with loaded %s", name, conflict)
        return DispatchResult(
            responded=False, reason=REASON_CONFLICT, specialist=name, actions=actions
        )

    # 3. The 8 GB rule. This is the branch that must never be got wrong.
    if available_ram_gb < min_ram:
        if multi_turn:
            # Sleeping the Main Brain would free RAM but lose the context it
            # holds, which is the only reason to escalate to *it* at all.
            # Record the gap and answer elsewhere.
            actions.append("insufficient_ram:multiturn_guard")
            log.warning(
                "dispatch: insufficient_ram for %s (%.1f < %.1f GB), multi-turn "
                "context present -> NOT loading, falling back to Main Brain",
                name,
                available_ram_gb,
                min_ram,
            )
            return DispatchResult(
                responded=False,
                reason=REASON_INSUFFICIENT_RAM,
                specialist=name,
                actions=actions,
            )
        if not main_brain.is_loaded():
            # Nothing to reclaim. Falling through would sleep a Main Brain
            # that is not resident, then load a specialist larger than the
            # free RAM -- the one combination that reliably reaches the OOM
            # killer. Refusing is the only safe branch.
            actions.append("insufficient_ram:no_reclaimable_memory")
            log.warning(
                "dispatch: insufficient_ram for %s (%.1f < %.1f GB) and Main "
                "Brain not resident -> nothing to reclaim, NOT loading",
                name,
                available_ram_gb,
                min_ram,
            )
            return DispatchResult(
                responded=False,
                reason=REASON_INSUFFICIENT_RAM,
                specialist=name,
                actions=actions,
            )
        # Main Brain is resident and no context is at stake: evicting it is
        # free, so the sleep below makes room. Fall through.

    # 4. Free the Main Brain's memory before the specialist needs it.
    slept = False
    post_sleep_ram = available_ram_gb
    if main_brain.is_loaded():
        if not main_brain.sleep():
            actions.append("sleep_failed")
            actions.append("insufficient_ram:main_brain_sleep_failed")
            return DispatchResult(
                responded=False, reason=REASON_INSUFFICIENT_RAM, specialist=name, actions=actions
            )
        slept = True
        if measure_available_ram is None:
            post_sleep_ram += main_brain.ram_footprint_gb
        else:
            try:
                post_sleep_ram = float(measure_available_ram())
                if not math.isfinite(post_sleep_ram) or post_sleep_ram < 0:
                    raise ValueError("invalid available RAM measurement")
            except Exception as exc:  # noqa: BLE001 - fail closed on measurement failure
                log.warning("dispatch: unable to measure available RAM: %s", exc)
                actions.append("insufficient_ram:measurement_failed")
                main_brain.wake()
                actions.append("wake(main_brain)")
                return DispatchResult(
                    responded=False,
                    reason=REASON_INSUFFICIENT_RAM,
                    specialist=name,
                    slept_main_brain=True,
                    actions=actions,
                )
        actions.append("sleep(main_brain)")
    else:
        actions.append("sleep(main_brain):already_asleep")

    # 4b. Re-check after the sleep. Sleeping frees the Main Brain's weights,
    #     and on an 8 GB machine that is the difference between fitting and
    #     not -- so the pre-sleep comparison in step 3 is not the last word.
    #     Then verify the sleep was actually enough: a 32B Main Brain and a 20
    #     GB specialist can each fit alone while neither can follow the other.
    if post_sleep_ram < min_ram:
        actions.append(f"insufficient_ram:after_sleep({post_sleep_ram:.1f}<{min_ram:.1f})")
        log.warning(
            "dispatch: %s needs %.1f GB but only %.1f GB would be free after "
            "sleeping the Main Brain -> NOT loading",
            name,
            min_ram,
            post_sleep_ram,
        )
        # Put the Main Brain back: we slept it, and we are not using the memory.
        if slept:
            main_brain.wake()
            actions.append("wake(main_brain)")
        return DispatchResult(
            responded=False,
            reason=REASON_INSUFFICIENT_RAM,
            specialist=name,
            slept_main_brain=slept,
            actions=actions,
        )

    # If inference fails, still release the specialist before restoring the
    # Main Brain. If cleanup fails, loading the Main Brain could exhaust RAM.
    response: Response | None = None
    server = None
    specialist_loaded = False
    cleanup_failed = False
    try:
        if runner is None:
            server = llama_server.LlamaServer(
                ctx=int(specialist.get("n_ctx", 8192)), port=llama_server.free_port()
            )
            server.start_ready(model_file)
        specialist_loaded = True
        actions.append("load(specialist)")
        if runner is None:
            from . import prompts

            reply = server.chat(prompts.assemble_specialist(specialist, briefing))
            answer = _extract_text(reply)
            if answer:
                response = Response(
                    text=answer,
                    resolved_at="L4.5_specialist",
                    metadata={"specialist": name, "quant": specialist["quant"]},
                )
        else:
            response = _normalise(runner(specialist, briefing))
    except Exception as exc:  # noqa: BLE001 - a specialist failure must not escape
        actions.append(f"specialist_raised:{type(exc).__name__}")
        log.warning("dispatch: specialist %s raised: %s", name, exc)
    finally:
        try:
            if server is not None:
                if server.unload() is not True:
                    raise RuntimeError("specialist unload was not confirmed")
            if specialist_loaded:
                actions.append("unload(specialist)")
        except Exception:
            cleanup_failed = True
            actions.append("specialist_cleanup_failed")
            log.exception("dispatch: failed to unload specialist %s", name)
        if slept and not cleanup_failed:
            main_brain.wake()
            actions.append("wake(main_brain)")

    if cleanup_failed or response is None or not response.ok():
        actions.append("specialist_failed")
        log.info(
            "dispatch: %s failed (%s), falling back",
            name,
            None if response is None else (response.metadata or {}).get("reason", response.error),
        )
        return DispatchResult(
            responded=False,
            reason=REASON_CLEANUP_FAILED if cleanup_failed else REASON_SPECIALIST_FAILED,
            specialist=name,
            loaded=specialist_loaded,
            slept_main_brain=slept,
            actions=actions,
            can_retry_main_brain=not cleanup_failed,
        )

    return DispatchResult(
        responded=True,
        reason=REASON_OK,
        response=response,
        specialist=name,
        loaded=specialist_loaded,
        slept_main_brain=slept,
        actions=actions,
    )


def _normalise(value: Any) -> Response:
    """Coerce a runner's return into a `Response`.

    A plain string is accepted as a successful answer because that is what a
    real completion looks like before wrapping; anything else without `.ok()`
    is treated as a failure rather than guessed at.
    """
    if isinstance(value, Response):
        return value
    if isinstance(value, str):
        if not value.strip():
            return _failed("empty_completion")
        return Response(text=value, resolved_at="L4.5_specialist")
    if hasattr(value, "ok") and hasattr(value, "resolved_at"):
        return value  # already Response-shaped
    return _failed(f"bad_runner_return: {type(value).__name__}")


def _failed(reason: str) -> Response:
    """Agent 3's failure shape, reused so the router handles both identically."""
    return Response(
        text="",
        resolved_at="L3_failed",
        error="model_unavailable",
        metadata={"reason": reason},
    )
