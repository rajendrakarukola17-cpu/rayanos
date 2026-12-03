"""Gear 0.5 — always-hot short-task worker.

The layer between "no model at all" (Gear 0 reflex + caches) and "spin up a
real LLM" (Gear 1). It handles the four shapes that are pure waste on a
larger model: ``single_tool``, ``short_gen``, ``extract``, ``translate_short``.

Design commitments
------------------
1. **Model-file-driven.** ``execute_short`` picks Qwen3.5-0.8B,
   BotPsy-0.8B, SmolLM2-135M or LFM2.5-1.2B from what is on disk. Nothing
   here branches on a build flag, so a host that has the files uses them.
2. **Never invent an answer.** If no worker can serve the request, the
   result is ``Response(text="", error="model_unavailable",
   resolved_at="L3_failed")``. An empty answer with a reason is debuggable;
   a made-up sentence is not.
3. **Escalation is not implemented here.** ``execute_short`` returns a
   ``Response`` and the router decides what happens next — Agent 4 owns that
   decision, and the literal marker below is where it goes.

Interface Agent 4 relies on
---------------------------
    Response(text, resolved_at, emotion=None, error=None, metadata={})
    execute_short(user_input, route_result) -> Response
    cleanup(text) -> str
    retry_reasoning(user_input, context) -> Response
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[4]
MODELS_DIR = _REPO_ROOT / "models"

# Task shapes Gear 0.5 owns. Anything else belongs to a heavier gear.
GEAR05_TASK_SHAPES = frozenset({"single_tool", "short_gen", "extract", "translate_short"})

# Below this the router should not trust Gear 0's shape guess.
CONFIDENCE_THRESHOLD = 0.80

# The marker Agent 4 replaces. Kept as a module constant so a test can assert
# the decision point still exists at the correct seam.
ESCALATION_MARKER = "# Agent 4 will handle escalation here"

# ---------------------------------------------------------------------------
# Model manifest — filename -> what the worker is for
# ---------------------------------------------------------------------------

WORKER_MODELS: dict[str, dict[str, Any]] = {
    "qwen3.5-0.8b-q5_k_m.gguf": {
        "role": "general",
        "shapes": {"short_gen", "extract", "translate_short"},
        "ctx": 8192,
        "keep_alive": 0,  # stays hot: this is the default short-task worker
    },
    "botpsy-0.8b-q4_k_m.gguf": {
        "role": "tools",
        "shapes": {"single_tool"},
        "ctx": 4096,
        "keep_alive": 0,
    },
    "smollm2-135m-q4_k_m.gguf": {
        "role": "cleanup",
        "shapes": {"short_gen"},
        "ctx": 2048,
        "keep_alive": 0,
    },
    "lfm2.5-1.2b-thinking-q4_k_m.gguf": {
        "role": "reasoning",
        "shapes": set(),  # on demand only, never auto-selected
        "ctx": 4096,
        "keep_alive": 0,  # unload immediately: ~1 GB is not worth holding
    },
}


def _have_module(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


# ---------------------------------------------------------------------------
# Response contract
# ---------------------------------------------------------------------------


@dataclass
class Response:
    """Gear 0.5's answer, or the reason there is none.

    ``resolved_at`` uses Agent 1's telemetry vocabulary plus two Gear 0.5
    values: ``L0.5`` for a worker answer and ``L3_failed`` for "we could not
    answer and must not pretend otherwise".
    """

    text: str
    resolved_at: str
    emotion: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def ok(self) -> bool:
        return self.error is None and bool(self.text)


def _unavailable(reason: str, shape: str) -> Response:
    """The only permitted failure shape: empty text plus a machine reason."""
    logger.warning("gear05 unavailable (%s) for shape=%s", reason, shape)
    return Response(
        text="",
        resolved_at="L3_failed",
        error="model_unavailable",
        metadata={"reason": reason},
    )


# ---------------------------------------------------------------------------
# Step 2a: cleanup() — the normalization everything else depends on
# ---------------------------------------------------------------------------


def cleanup(text: str) -> str:
    """Collapse whitespace and tighten punctuation around commas.

    ``cleanup('  hello  ,   world  ')`` -> ``'hello, world'``

    Rules, deliberately few:
      * strip the ends;
      * collapse every run of whitespace to one space;
      * remove spaces before ``, . ; : ! ?`` and ensure exactly one space after
        a comma/semicolon when text follows;
      * drop a space after an opening bracket and before a closing one.
    """
    if not text:
        return ""
    out = re.sub(r"\s+", " ", text).strip()

    # " ," / " ." / " ;" / " :" / " !" / " ?" -> attached punctuation
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)

    # Exactly one space after a comma or semicolon when a word follows,
    # except inside a number ("1,000") where a space would corrupt it.
    out = re.sub(r"([,;])(?=([^\s\d]))", r"\1 ", out)

    # Brackets hug their contents.
    out = re.sub(r"([(\[])\s+", r"\1", out)
    out = re.sub(r"\s+([)\]])", r"\1", out)

    return out.strip()


# ---------------------------------------------------------------------------
# Step 2b: JSON mode — the thing short workers are most often asked for
# ---------------------------------------------------------------------------


def parse_json_mode(raw: str) -> dict[str, Any]:
    """Parse a model's JSON-mode reply, refusing to guess.

    Models wrap JSON in prose, fences, or trailing commentary. We strip a
    fence and take the outermost balanced ``{...}``; if what remains is not
    valid JSON we raise instead of repairing it, because a repaired object is
    a fabricated one.
    """
    if not raw or not raw.strip():
        raise ValueError("empty JSON-mode reply")

    text = raw.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1).strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError(f"no JSON object in reply: {text[:80]!r}")
    candidate = text[start : end + 1]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in reply: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"JSON-mode reply was {type(parsed).__name__}, not object")
    return parsed


def validate_tool_call(payload: dict[str, Any]) -> tuple[bool, str]:
    """Check a `single_tool` payload against the live tool schema.

    Returns ``(ok, reason)``. Validates against ``tools.TOOL_SCHEMAS`` rather
    than a local copy so a renamed or removed tool fails here instead of
    failing at dispatch time in the router.
    """
    name = payload.get("name") or payload.get("tool")
    if not name:
        return False, "no tool name"

    try:
        from . import tools as celina_tools
    except Exception as exc:  # pragma: no cover - tools always importable
        return False, f"tool schema unavailable: {exc}"

    schema = None
    for entry in getattr(celina_tools, "TOOL_SCHEMAS", []):
        fn = entry.get("function", {}) if isinstance(entry, dict) else {}
        if fn.get("name") == name:
            schema = fn
            break
    if schema is None:
        return False, f"unknown tool {name!r}"

    args = payload.get("arguments", payload.get("args", {}))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return False, "arguments are not valid JSON"
    if not isinstance(args, dict):
        return False, "arguments are not an object"

    params = schema.get("parameters", {}) or {}
    required = params.get("required", []) or []
    missing = [r for r in required if r not in args]
    if missing:
        return False, f"missing required argument(s): {', '.join(missing)}"

    # Key-presence, not truthiness: a tool that declares `"properties": {}`
    # takes no arguments at all, so any argument it receives is invented.
    if "properties" in params:
        properties = params.get("properties") or {}
        unknown = [k for k in args if k not in properties]
        if unknown:
            # Not fatal in JSON Schema terms, but for a 0.8B model an invented
            # argument is a strong sign the tool was misselected.
            return False, f"unknown argument(s): {', '.join(unknown)}"
    return True, "ok"


# ---------------------------------------------------------------------------
# Step 2c: worker selection — by file presence, never by flag
# ---------------------------------------------------------------------------


def available_workers() -> dict[str, Path]:
    """Map role -> model path for every worker model actually on disk."""
    found: dict[str, Path] = {}
    for filename, spec in WORKER_MODELS.items():
        path = MODELS_DIR / filename
        if path.exists() and path.stat().st_size > 0:
            found[spec["role"]] = path
    return found


def _pick_worker(shape: str, workers: dict[str, Path]) -> tuple[str, Path] | None:
    """Choose the worker for ``shape``, preferring the specialised one."""
    preference: tuple[str, ...]
    if shape == "single_tool":
        preference = ("tools", "general", "reasoning")
    elif shape in {"extract", "translate_short"}:
        preference = ("general", "tools", "reasoning")
    elif shape == "short_gen":
        preference = ("general", "cleanup", "reasoning")
    else:
        preference = ("general", "reasoning")
    for role in preference:
        if role in workers:
            return role, workers[role]
    return None


# ---------------------------------------------------------------------------
# Step 2d: the generator hook
# ---------------------------------------------------------------------------
#
# Injected rather than imported so the tests can drive every branch without a
# GGUF file or a llama-server process. The production default talks to
# llama-server exactly as gear0 does.
Generator = Callable[[str, str, dict[str, Any]], str]


def _llama_generate(model_path: Path, prompt: str, options: dict[str, Any]) -> str:
    """Default generator: one completion from the worker via llama-server.

    ``keep_alive`` is forwarded whenever the key is *present*, including ``0``.
    ``0`` means "unload as soon as this request finishes" and is the entire
    point of the on-demand reasoning worker; testing it with truthiness would
    silently drop exactly the value that matters. llama-server takes it in the
    request body, which is where ``chat(**kwargs)`` puts it.
    """
    from .llama_server import LlamaServer

    server = LlamaServer(
        model_path=str(model_path),
        ctx=int(options.get("ctx", 4096)),
        port=int(options.get("port", 8081)),
    )
    messages = [{"role": "user", "content": prompt}]
    kwargs: dict[str, Any] = {"temperature": float(options.get("temperature", 0.2))}
    if options.get("json_mode"):
        kwargs["response_format"] = {"type": "json_object"}
    if options.get("max_tokens"):
        kwargs["max_tokens"] = int(options["max_tokens"])
    # `is not None`, not truthiness: 0 is a meaningful value here.
    if options.get("keep_alive") is not None:
        kwargs["keep_alive"] = int(options["keep_alive"])

    try:
        # llama-server is a separate process; a cold worker must be started (or
        # woken) before the request, otherwise chat() dies on ECONNREFUSED and
        # the caller reports "worker failed" for what is really a lifecycle bug.
        #
        # Probed through getattr on purpose: LlamaServer exposes health()/wake(),
        # but a double that only models chat() is still a valid server for the
        # purposes of this function, and forcing every test double to grow
        # lifecycle methods couples them to this implementation.
        health = getattr(server, "health", None)
        wake = getattr(server, "wake", None)
        if callable(health) and not health():
            if not (callable(wake) and wake()):
                # RuntimeError, not voice_backends.ModelNotAvailable: the
                # only handler for this is the blanket `except Exception` in
                # execute_short(), so the type carries no meaning here. Borrowing
                # voice_backends' exception would add a gear05 -> voice_backends
                # dependency edge and drag both it and landlock_policy into the
                # core reachability set, which is a lie: this worker is optional.
                raise RuntimeError(f"llama-server for {model_path.name} never became reachable")
        reply = server.chat(messages, **kwargs)
        return str(reply.get("choices", [{}])[0].get("message", {}).get("content", ""))
    finally:
        # keep_alive=0 promises the ~1 GB is released when the answer is out.
        # The request parameter asks llama-server to unload; terminating the
        # process guarantees it even if the server ignored the parameter.
        if options.get("keep_alive") is not None and int(options["keep_alive"]) == 0:
            unload = getattr(server, "unload", None)
            if callable(unload):
                try:
                    unload()
                except Exception as exc:  # unloading is best-effort, never fatal
                    logger.debug("could not unload %s: %s", model_path.name, exc)


def _generator_for(model_path: Path) -> Generator:
    """Return the callable used to run ``model_path``.

    Module-level so a test (or a future backend swap) can replace it once.
    """
    return lambda prompt, _shape, options: _llama_generate(model_path, prompt, options)


def execute_short(
    user_input: str,
    route_result: dict[str, Any] | None = None,
    *,
    generator: Generator | None = None,
    workers: dict[str, Path] | None = None,
) -> Response:
    """Serve one short task, or report honestly that no worker can.

    ``generator`` and ``workers`` exist for tests; in production both are
    derived from the filesystem.
    """
    started = time.monotonic()
    route = route_result or {}
    shape = str(route.get("task_shape", "general"))
    confidence = route.get("confidence")

    # 1. Is this ours at all?
    if shape not in GEAR05_TASK_SHAPES:
        return _unavailable(f"shape {shape!r} not served by Gear 0.5", shape)

    # 2. Do we trust the shape? A low-confidence guess gets a heavier gear,
    #    not a wrong fast answer.
    try:
        conf = float(confidence) if confidence is not None else None
    except (TypeError, ValueError):
        conf = None
    if conf is not None and conf < CONFIDENCE_THRESHOLD:
        return _unavailable(f"route confidence {conf:.2f} < {CONFIDENCE_THRESHOLD:.2f}", shape)

    # 3. Is there a worker for it?
    available = workers if workers is not None else available_workers()
    picked = _pick_worker(shape, available)
    if picked is None:
        return _unavailable(f"no worker model on disk in {MODELS_DIR}", shape)
    role, model_path = picked

    # 4. Run it.
    clean_input = cleanup(user_input)
    prompt = _build_prompt(shape, clean_input)
    options = {
        "ctx": WORKER_MODELS.get(model_path.name, {}).get("ctx", 4096),
        "json_mode": shape == "single_tool",
    }
    run = generator or _generator_for(model_path)
    try:
        raw = run(prompt, shape, options)
    except Exception as exc:  # a dead worker is "unavailable", never a 500
        return _unavailable(f"worker {role} failed: {exc}", shape)

    if not raw or not raw.strip():
        return _unavailable(f"worker {role} returned nothing", shape)

    # 5. Post-process per shape, failing closed on bad output.
    if shape == "single_tool":
        try:
            payload = parse_json_mode(raw)
        except ValueError as exc:
            return _unavailable(f"tool call not parseable: {exc}", shape)
        ok, reason = validate_tool_call(payload)
        if not ok:
            return _unavailable(f"invalid tool call: {reason}", shape)
        return Response(
            text=json.dumps(payload, ensure_ascii=False),
            resolved_at="L0.5",
            metadata={
                "worker": role,
                "model": model_path.name,
                "tool": payload.get("name") or payload.get("tool"),
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
            },
        )

    return Response(
        text=cleanup(raw),
        resolved_at="L0.5",
        metadata={
            "worker": role,
            "model": model_path.name,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
        },
    )


def _build_prompt(shape: str, user_input: str) -> str:
    """Shape-specific instruction. Short by design: this is a 0.8B worker."""
    if shape == "single_tool":
        return (
            'Emit exactly one JSON object {"name": ..., "arguments": {...}} '
            "choosing one tool for the request. No prose.\n"
            f"Request: {user_input}"
        )
    if shape == "extract":
        return f"Extract the requested fields as compact JSON. No prose.\nText: {user_input}"
    if shape == "translate_short":
        return f"Translate faithfully, preserving names and numbers. Output the translation only.\n{user_input}"
    return f"Answer briefly and directly.\n{user_input}"


def retry_reasoning(user_input: str, context: str | None = None) -> Response:
    """Second attempt on a short task, using the thinking model on demand.

    Loads LFM2.5-1.2B-Thinking with ``keep_alive=0`` so ~1 GB is released as
    soon as the answer is out. Kept out of :func:`execute_short` so a cheap
    answer never pays for a reasoning model it did not need.
    """
    workers = available_workers()
    if "reasoning" not in workers:
        return _unavailable("no reasoning worker on disk", "retry_reasoning")

    model_path = workers["reasoning"]
    prompt = _build_prompt("short_gen", cleanup(user_input))
    if context:
        prompt = f"{prompt}\n\nContext: {cleanup(context)}"
    started = time.monotonic()
    try:
        raw = _llama_generate(
            model_path,
            prompt,
            {"ctx": WORKER_MODELS[model_path.name]["ctx"], "keep_alive": 0, "temperature": 0.1},
        )
    except Exception as exc:
        return _unavailable(f"reasoning worker failed: {exc}", "retry_reasoning")
    if not raw or not raw.strip():
        return _unavailable("reasoning worker returned nothing", "retry_reasoning")
    return Response(
        text=cleanup(raw),
        resolved_at="L0.5",
        metadata={
            "worker": "reasoning",
            "model": model_path.name,
            "keep_alive": 0,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
        },
    )


def backend_status() -> dict[str, str]:
    """Which Gear 0.5 workers are present. Mirrors ``gear0.backend_status()``."""
    workers = available_workers()
    status = {role: "present" for role in workers}
    for spec in WORKER_MODELS.values():
        status.setdefault(spec["role"], "absent")
    return status


# Agent 4 will handle escalation here


__all__ = [
    "CONFIDENCE_THRESHOLD",
    "ESCALATION_MARKER",
    "GEAR05_TASK_SHAPES",
    "MODELS_DIR",
    "Response",
    "WORKER_MODELS",
    "available_workers",
    "backend_status",
    "cleanup",
    "execute_short",
    "parse_json_mode",
    "retry_reasoning",
    "validate_tool_call",
]
