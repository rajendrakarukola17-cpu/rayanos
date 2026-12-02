"""llama.cpp server (llama-server) client with sleep-mode hot-switching hooks."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse


class LlamaCppClient:
    """Lightweight HTTP client for llama-server OpenAI-compatible endpoints."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        raw_url = base_url or os.environ.get("CELINA_LLAMA_SERVER_URL", "http://127.0.0.1:8080")
        # B310: urlopen() would happily follow file:// or an arbitrary scheme, and
        # this URL is operator-settable via CELINA_LLAMA_SERVER_URL or a caller
        # argument. Refuse anything that is not plain HTTP(S) rather than annotate
        # the call as safe -- an annotation here would be disabling a real check.
        scheme = urlparse(raw_url).scheme.lower()
        if scheme not in {"http", "https"}:
            raise ValueError(
                f"llama-server URL must be http(s), got scheme {scheme!r}: refusing "
                "(CELINA_LLAMA_SERVER_URL / base_url)"
            )
        self.base_url = raw_url.rstrip("/")
        self.timeout = float(timeout)

    def health(self) -> bool:
        """Return True if llama-server /health responds with 200 OK."""
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 5.0)) as resp:  # nosec B310 — scheme is validated in __init__ (http/https only)
                return int(getattr(resp, "status", 0)) == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def chat_completions(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str = "local",
        temperature: float = 0.45,
        max_tokens: int = 550,
        stream: bool = False,
        tools: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call llama-server /v1/chat/completions and return parsed JSON response."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": bool(stream),
        }
        if tools:
            payload["tools"] = tools
        if extra:
            payload.update(extra)

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310 — scheme is validated in __init__ (http/https only)
            raw = resp.read().decode("utf-8")
        return dict(json.loads(raw))

    def unload_model(self, model: str) -> bool:
        """Hook for sleep-mode hot-switching: unload a loaded model from llama-server."""
        body = json.dumps({"model": model}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/models/unload",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 10.0)) as resp:  # nosec B310 — scheme is validated in __init__ (http/https only)
                return int(getattr(resp, "status", 0)) in (200, 204)
        except (urllib.error.URLError, TimeoutError, OSError):
            return False
