"""Provider-specific transport helpers: bounded retry, payload adaptation, and stream delta separation."""
import random
import time
from typing import Any, Callable, Optional

from celina_pkg.provider_profiles import get_profile

RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 503, 529})


def is_retryable_status(status_code: int) -> bool:
    """Retry 408/425/429 and 5xx (including 503, 529); never retry other 4xx."""
    if status_code in RETRYABLE_STATUS_CODES:
        return True
    return status_code >= 500


def request_with_retry(
    send_fn: Callable[[], Any],
    *,
    max_attempts: int = 3,
    max_backoff_s: float = 1.3,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Execute send_fn() with bounded jittered backoff on retryable HTTP status codes."""
    last_exc: Optional[Exception] = None
    for attempt in range(max_attempts):
        resp = send_fn()
        status = getattr(resp, "status_code", 200)
        if status < 400:
            return resp
        if not is_retryable_status(status) or attempt == max_attempts - 1:
            return resp
        base = min(max_backoff_s, 0.2 * (2 ** attempt))
        jitter = random.uniform(0.0, min(0.3, max_backoff_s - base))
        sleep_fn(min(max_backoff_s, base + jitter))
    if last_exc is not None:
        raise last_exc
    return None


def build_payload(
    base_payload: dict[str, Any],
    model_id: str,
    reasoning_effort: Optional[str] = None,
) -> dict[str, Any]:
    """Attach reasoning effort only when the model profile supports reasoning."""
    payload = dict(base_payload)
    if reasoning_effort:
        prof = get_profile(model_id)
        if prof is not None and prof.supports_reasoning:
            payload["reasoning"] = {"effort": reasoning_effort}
    return payload


def extract_stream_delta(
    chunk: dict[str, Any],
    *,
    include_reasoning: bool = False,
) -> tuple[str, str]:
    """Return (visible_content, reasoning_text) from a streaming delta chunk."""
    choices = chunk.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ("", "")
    delta = choices[0].get("delta") or {}
    if not isinstance(delta, dict):
        return ("", "")
    content = str(delta.get("content") or "")
    reasoning = str(delta.get("reasoning_content") or delta.get("reasoning") or "")
    if include_reasoning and reasoning and not content:
        return (reasoning, reasoning)
    return (content, reasoning)
