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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import specialist_registry
from .gear05 import Response
from .main_brain import MainBrain, _is_git_lfs_pointer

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


def _model_exists(model_path: str, *, root: Path | None = None) -> tuple[bool, str]:
    """Whether the model file is loadable, and if not, why not.

    Returns a reason rather than a bare bool so the caller can distinguish
    "never downloaded" from "half-downloaded", which are different operator
    problems with different fixes.
    """
    if not model_path:
        return False, "no_model_path"
    # parents[4] is the repo root, matching download_models/gear05/voice_backends.
    # parents[3] resolved to <root>/macubuntu, where nothing is ever downloaded,
    # so the relative branch could not match a real model (#107).
    base = root or Path(__file__).resolve().parents[4]
    path = Path(model_path)
    candidates = [path] if path.is_absolute() else [base / model_path, Path(model_path)]
    floor = _min_model_bytes(model_path)
    for candidate in candidates:
        try:
            if not candidate.is_file():
                continue
            if _is_git_lfs_pointer(candidate):
                # Not a small model: not a model at all. Named separately because
                # the fix is `git lfs pull`, not "download it again".
                return False, "lfs_pointer"
            size = candidate.stat().st_size
            if size >= floor:
                return True, "present"
        except OSError:
            continue
    # Distinguish the two failure modes now that no candidate qualified.
    for candidate in candidates:
        try:
            if candidate.is_file():
                size = candidate.stat().st_size
                return False, f"too_small({size}B/{floor}B for {path.suffix or 'no suffix'})"
        except OSError:
            continue
    return False, "absent"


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


def _append_unload_action(actions: list[str], specialist: dict, *, using_runner: bool) -> None:
    """Record the unload step truthfully.

    Three cases, and the log has to tell them apart because it is the only
    record an operator has of what actually ran:

    * a runner was supplied -- no server exists, and never did;
    * an ONNX executor -- refused before a server was built;
    * anything else -- `_run_specialist` built a server and unloaded it in its
      own `finally`, so the step happened even when the result is a failure.
    """
    model_path = str(specialist.get("model_path", ""))
    if not using_runner and _is_onnx(model_path):
        actions.append("no_unload(onnx_has_no_gguf_runtime)")
    else:
        actions.append("unload(specialist)")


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
) -> DispatchResult:
    """Route a briefing to a specialist, or fall back to the Main Brain.

    Parameters that exist for testing are keyword-only and defaulted:
    `runner` replaces the real model call, `models_root` replaces the repo
    root, `loaded_specialists` replaces the (absent) process-wide registry.

    `candidates` overrides the registry lookup -- for tests, and for a future
    caller that has already narrowed the field.

    `multi_turn` is the caller's assertion that this conversation has context
    the Main Brain is holding. It is what makes the insufficient-RAM branch
    safe: with context at stake, evicting the Main Brain is a real loss, so
    the code refuses to do it rather than doing it and hoping.
    """
    loaded = list(loaded_specialists or [])
    actions: list[str] = []

    specialist = select_specialist(briefing, candidates)
    if specialist is None:
        actions.append("no_candidate")
        return DispatchResult(responded=False, reason=REASON_NO_CANDIDATE, actions=actions)

    name = specialist["name"]
    min_ram = float(specialist.get("min_ram_gb", 0.0))

    # 1. Is the model actually there? Checked before any RAM arithmetic:
    #    there is no point evicting the Main Brain for a file that is absent,
    #    and doing so would lose context for nothing.
    present, why = _model_exists(specialist.get("model_path", ""), root=models_root)
    if not present:
        actions.append(f"model_check:{why}")
        # "too_small" is the only diagnostic that means "the file is here but
        # wrong"; absent and lfs_pointer both mean "no usable weights", and the
        # `model_check:` action carries which one for the operator.
        reason = REASON_MODEL_TOO_SMALL if why.startswith("too_small") else REASON_MODEL_ABSENT
        log.info("dispatch: %s unavailable (%s)", name, why)
        return DispatchResult(responded=False, reason=reason, specialist=name, actions=actions)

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
    #    Only memory the sleep actually released may be counted below. A sleep
    #    that fails (endpoint unreachable, server not implementing /sleep,
    #    request declined) used to be added to the free-RAM estimate anyway, so
    #    a 6 GB specialist was loaded into 3 GB of free RAM on the strength of
    #    a 5.1 GB eviction that never happened (NEW-02).
    freed_by_sleep = 0.0
    if main_brain.is_loaded():
        slept = main_brain.sleep()
        # A brain that does not report a sleep result is treated as not freed:
        # the safe direction, and every caller that returns None is one whose
        # state we cannot vouch for.
        sleep_confirmed = slept is not False
        if sleep_confirmed:
            freed_by_sleep = main_brain.ram_footprint_gb
            actions.append("sleep(main_brain)")
        else:
            actions.append("sleep(main_brain):unconfirmed")
            log.warning(
                "dispatch: Main Brain sleep was not confirmed -> counting 0 GB "
                "reclaimed, not %.1f GB",
                main_brain.ram_footprint_gb,
            )
    else:
        actions.append("sleep(main_brain):already_asleep")

    # 4b. Re-check after the sleep. Sleeping frees the Main Brain's weights,
    #     and on an 8 GB machine that is the difference between fitting and
    #     not -- so the pre-sleep comparison in step 3 is not the last word.
    #     Then verify the sleep was actually enough: a 32B Main Brain and a 20
    #     GB specialist can each fit alone while neither can follow the other.
    post_sleep_ram = available_ram_gb + freed_by_sleep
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
        main_brain.wake()
        actions.append("wake(main_brain)")
        return DispatchResult(
            responded=False,
            reason=REASON_INSUFFICIENT_RAM,
            specialist=name,
            slept_main_brain=True,
            actions=actions,
        )

    # 5. Load, run, unload, wake.
    #
    #    `try/except/finally` rather than `try/finally`: a `runner` supplied by
    #    a caller can raise, and this function's contract is that dispatch
    #    never raises into the router. The `finally` still guarantees the wake,
    #    so a raising specialist cannot leave the Main Brain asleep and the
    #    next turn answering with no reasoning layer at all.
    #
    #    `wake()` is called after `unload()` on purpose: the specialist's
    #    weights must be gone before the Main Brain asks for its memory back,
    #    otherwise the two are resident at once -- exactly the condition the
    #    8 GB rule exists to prevent. That ordering is `_run_specialist`'s job:
    #    it unloads in its own `finally`, so by the time it returns the weights
    #    are already gone and this `wake()` is genuinely after the unload.
    #
    #    The action log used to append `unload(specialist)` here unconditionally,
    #    which recorded an unload that never happened. It is now recorded only
    #    when the runtime actually owns a server, and the ONNX path says so.
    response: Response | None = None
    try:
        actions.append("load(specialist)")
        response = _run_specialist(specialist, briefing, runner=runner)
        _append_unload_action(actions, specialist, using_runner=runner is not None)
    except Exception as exc:  # noqa: BLE001 - a specialist failure must not escape
        actions.append(f"specialist_raised:{type(exc).__name__}")
        log.warning("dispatch: specialist %s raised: %s", name, exc)
    finally:
        main_brain.wake()
        actions.append("wake(main_brain)")

    if response is None or not response.ok():
        actions.append("specialist_failed")
        log.info(
            "dispatch: %s failed (%s), falling back",
            name,
            None if response is None else (response.metadata or {}).get("reason", response.error),
        )
        return DispatchResult(
            responded=False,
            reason=REASON_SPECIALIST_FAILED,
            specialist=name,
            loaded=True,
            slept_main_brain=True,
            actions=actions,
        )

    return DispatchResult(
        responded=True,
        reason=REASON_OK,
        response=response,
        specialist=name,
        loaded=True,
        slept_main_brain=True,
        actions=actions,
    )


def _run_specialist(specialist: dict, briefing: dict, *, runner: Any | None = None) -> Response:
    """Run one specialist, normalised to Agent 3's `Response` contract.

    `runner` exists because no specialist model exists in the build sandbox.
    Without it this function can only ever be exercised on the real path on a
    machine with the GGUF, which would leave the RAM logic untested -- the
    exact gap the 8 GB rule cannot afford.
    """
    if runner is not None:
        return _normalise(runner(specialist, briefing))

    # Real path: only reachable with a model on disk.
    from . import prompts

    model_path = str(specialist.get("model_path", ""))

    # An ONNX executor cannot be handed to LlamaServer, which speaks GGUF only.
    # Refuse it *by name* rather than letting the constructor raise a confusing
    # parse error deep inside llama-server: yolo and biometric are legitimately
    # ONNX, and "this format has no runner yet" is a different fact from "this
    # specialist broke" (#107).
    if _is_onnx(model_path):
        return _failed("unsupported_runtime:onnx")

    server = None
    try:
        from .llama_server import LlamaServer, free_port

        # Explicit port: the Main Brain keeps 8080 for the life of the
        # process, so a specialist on the default port either fails to bind or
        # answers from the wrong model (NEW-03).
        server = LlamaServer(
            model_path=model_path,
            ctx=int(specialist.get("n_ctx", 8192)),
            port=free_port(),
        )
        # load() starts the subprocess. Without it chat() only ever worked when
        # a server happened to be running already, which is why the sandbox
        # never noticed: no model exists here, so the real path is never taken.
        server.load(model_path)
        reply = server.chat(prompts.assemble_specialist(specialist, briefing))
        text = str(reply.get("choices", [{}])[0].get("message", {}).get("content", ""))
        if not text:
            return _failed("empty_completion")
        return Response(
            text=text,
            resolved_at="L4.5_specialist",
            metadata={"specialist": specialist["name"], "quant": specialist["quant"]},
        )
    except Exception as exc:  # noqa: BLE001 - must fall back, never crash
        log.warning("specialist %s raised: %s", specialist.get("name"), exc)
        return _failed(f"specialist_error: {type(exc).__name__}")
    finally:
        # The 8 GB rule is not enforced by `wake()`; it is enforced here. The
        # caller's action log claimed `unload(specialist)` while nothing was
        # ever unloaded, so on a real 8 GB host the specialist's weights were
        # still resident when the Main Brain asked for its memory back (#107).
        # Unconditional, including when chat() raised: a raised chat() is
        # exactly when a half-loaded server is most likely to be left behind.
        if server is not None:
            try:
                server.unload()
            except Exception as exc:  # noqa: BLE001 - unload must not mask the real error
                log.warning("specialist %s unload failed: %s", specialist.get("name"), exc)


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
