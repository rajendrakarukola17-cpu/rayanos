"""Deterministic L0 in-memory cache for Celina (<1 ms lookup before any model is called)."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from typing import Any


class L0Cache:
    """Fast, deterministic, in-memory LRU+TTL cache for normalized prompts."""

    def __init__(self, max_entries: int = 512, ttl_seconds: float = 300.0) -> None:
        self._max_entries = max(1, int(max_entries))
        self._ttl_seconds = max(0.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _normalize_text(text: str) -> str:
        return " ".join(text.strip().lower().split())

    def make_key(
        self,
        *,
        messages: list[dict[str, Any]],
        gear: str = "fast",
        model: str = "",
    ) -> str:
        """Build a deterministic SHA-256 key from normalized messages, gear, and model."""
        parts: list[str] = [f"gear={gear}", f"model={model}"]
        for msg in messages:
            role = str(msg.get("role", "")).strip().lower()
            content = self._normalize_text(str(msg.get("content", "")))
            parts.append(f"{role}:{content}")
        raw = "\n".join(parts)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def lookup(self, key: str) -> dict[str, Any] | None:
        """Return cached response dict if present and unexpired, else None."""
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                self._misses += 1
                return None
            expires_at, payload = item
            if self._ttl_seconds > 0 and now > expires_at:
                del self._entries[key]
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return dict(payload)

    def store(self, key: str, payload: dict[str, Any]) -> None:
        """Store a deterministic response in the L0 cache."""
        expires_at = time.monotonic() + self._ttl_seconds if self._ttl_seconds > 0 else float("inf")
        with self._lock:
            self._entries[key] = (expires_at, dict(payload))
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total, 4) if total else 0.0,
                "size": len(self._entries),
                "max_entries": self._max_entries,
            }


_DEFAULT_L0_CACHE: L0Cache | None = None


def get_l0_cache() -> L0Cache:
    global _DEFAULT_L0_CACHE
    if _DEFAULT_L0_CACHE is None:
        _DEFAULT_L0_CACHE = L0Cache()
    return _DEFAULT_L0_CACHE
