"""Best-effort, bounded pipeline events, with an asynchronous JSONL mirror.

Only publish non-sensitive metadata: the mirror is local but persists on disk.
A full queue or filesystem error drops events rather than blocking inference.
"""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import Callable
import functools
import json
import logging
import math
import os
from pathlib import Path
import queue as thread_queue
import threading
import time
from typing import Any
import uuid

log = logging.getLogger(__name__)

# The request currently being served by this thread/task. A ContextVar rather
# than a module global: two concurrent ask() calls must not stamp each other's
# events, and a global would interleave them. Events emitted outside any request
# carry no id at all, so a consumer can tell "not part of a request" from
# "part of request X" without guessing.
_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "celina_event_request_id", default=None
)


def current_request_id() -> str | None:
    """The request id this thread/task is emitting under, if any."""
    return _request_id.get()


def new_request_id() -> str:
    """Mint an id for one request. Call it at the entry point, not per event."""
    return uuid.uuid4().hex


def set_request_id(request_id: str | None) -> contextvars.Token:
    """Bind events emitted from here on to `request_id`. Return a reset token."""
    return _request_id.set(request_id)


def reset_request_id(token: contextvars.Token) -> None:
    """Undo `set_request_id`. Must run in a finally, or the id leaks into the
    next request served by the same thread."""
    _request_id.reset(token)


def wrap_thread_callable(func: Callable[..., Any]) -> Callable[..., Any]:
    """Bind the caller's context to `func`, for use as a thread/submit target.

    `threading.Thread` and `ThreadPoolExecutor.submit` start the target in a
    *fresh, empty* context. A ContextVar set in the request thread is therefore
    invisible there -- `current_request_id()` returns None and any event the
    child emits is unstamped. Copy the context at spawn time and run the target
    inside it.

    The copy is taken when this is *called*, which is the spawning thread, so
    it captures that request's id and nothing else. Each child gets its own
    copy; children cannot see each other's, and a later change in the parent
    does not reach a child already running.
    """
    ctx = contextvars.copy_context()

    @functools.wraps(func)
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        return ctx.run(func, *args, **kwargs)

    return _wrapped


_lock = threading.Lock()
_subscribers: dict[asyncio.Queue, asyncio.AbstractEventLoop] = {}
_mirror_queue: thread_queue.Queue = thread_queue.Queue(maxsize=1000)
_writer_lock = threading.Lock()
_writer_started = False
MAX_BYTES = 10 * 1024 * 1024


def event_path() -> Path:
    default = (
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        / "celina"
        / "events.jsonl"
    )
    return Path(os.environ.get("CELINA_EVENTS_FILE", str(default))).expanduser()


def subscribe() -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    with _lock:
        _subscribers[queue] = asyncio.get_running_loop()
    return queue


def unsubscribe(queue: asyncio.Queue) -> None:
    with _lock:
        _subscribers.pop(queue, None)


def _deliver(queue: asyncio.Queue, event: dict[str, Any]) -> None:
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        log.debug("pipeline subscriber queue full; event dropped")


def _append(event: dict[str, Any]) -> None:
    if event.get("type") == "pipeline.route":
        # A model-generated task shape is not necessarily a safe label. Never
        # persist arbitrary model output (which could echo a user prompt).
        event = dict(event)
        source = event.get("payload", {})
        payload = {}
        task_shape = source.get("task_shape")
        intent = source.get("intent")
        if isinstance(task_shape, str) and task_shape in {
            "general",
            "coding",
            "math",
            "writing",
            "research",
            "data",
            "chat",
            "single_tool",
            "short_gen",
            "extract",
            "translate_short",
            "debug",
        }:
            payload["task_shape"] = task_shape
        elif "task_shape" in source:
            payload["task_shape"] = "other"
        if isinstance(intent, str) and intent in {
            "coder",
            "math",
            "chat",
            "writer",
            "research",
            "data",
        }:
            payload["intent"] = intent
        elif "intent" in source:
            payload["intent"] = "other"
        confidence = source.get("confidence")
        if (
            isinstance(confidence, (int, float))
            and not isinstance(confidence, bool)
            and 0 <= confidence <= 1
            and math.isfinite(confidence)
        ):
            payload["confidence"] = confidence
        event["payload"] = payload
    line = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(line) > MAX_BYTES:
        log.debug("pipeline event exceeds mirror cap; dropped")
        return
    path = event_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # The mirror is intended for one Celina daemon. No cross-process locking is
    # claimed; multiple writers may race at rotation.
    if path.exists() and path.stat().st_size + len(line) > MAX_BYTES:
        os.replace(path, path.with_name(path.name + ".1"))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "ab") as stream:
        stream.write(line)


def _writer() -> None:
    while True:
        event = _mirror_queue.get()
        try:
            _append(event)
        except (OSError, TypeError, ValueError):
            log.debug("pipeline mirror write failed", exc_info=True)
        finally:
            _mirror_queue.task_done()


def _start_writer() -> None:
    global _writer_started
    if _writer_started:
        return
    with _writer_lock:
        if not _writer_started:
            threading.Thread(target=_writer, name="celina-event-mirror", daemon=True).start()
            _writer_started = True


def emit(event_type: str, payload: dict[str, Any]) -> None:
    request_id = _request_id.get()
    event: dict[str, Any] = {"type": event_type, "payload": dict(payload), "timestamp": time.time()}
    if request_id is not None:
        # Top-level, not inside payload: the payload is what tests and the
        # dashboard shape-match on, and an extra key there would be a silent
        # schema change for every existing consumer.
        event["request_id"] = request_id
    with _lock:
        subscribers = tuple(_subscribers.items())
    for queue, loop in subscribers:
        try:
            # Keep the original in-process event shape for existing subscribers.
            delivered = {"type": event_type, "payload": dict(payload)}
            if request_id is not None:
                delivered["request_id"] = request_id
            loop.call_soon_threadsafe(_deliver, queue, delivered)
        except RuntimeError:
            unsubscribe(queue)
    try:
        _start_writer()
        _mirror_queue.put_nowait(event)
    except (thread_queue.Full, RuntimeError, OSError):
        log.debug("pipeline mirror queue full or unavailable; event dropped")
