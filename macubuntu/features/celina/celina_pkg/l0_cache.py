"""Deterministic L0 in-memory cache for Celina (<1 ms lookup before any model is called)."""

from __future__ import annotations

import ast
import datetime
import hashlib
import json
import operator
import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import telemetry
from .sqlite_utils import init_production_db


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
        conversation_id: str | None = None,
    ) -> str:
        """Build a deterministic SHA-256 key from normalized messages, gear, and model.

        `conversation_id` scopes a hit to one conversation. It is optional and
        defaults to None, which reproduces the previous global behaviour --
        callers are migrated deliberately rather than by changing what a cache
        hit means under them.

        Why the scope matters: the router builds `messages` as a *single* user
        turn for the tier-1/tier-2 paths, so in practice this key is the prompt
        text plus gear and model -- it does not vary with conversation history.
        Without a conversation in the key, two different conversations that ask
        the same question share one cached answer, and -- more visibly -- a
        conversation that was just cleared is still answered from the cache
        entry created before the clear.

        Note `gear` and `model` are already part of the key. A finding that
        claimed they were missing was checked and was wrong; only the
        conversation scope was genuinely absent.
        """
        parts: list[str] = [f"gear={gear}", f"model={model}"]
        if conversation_id is not None:
            parts.append(f"conversation={conversation_id}")
        for msg in messages:
            role = str(msg.get("role", "")).strip().lower()
            content = self._normalize_text(str(msg.get("content", "")))
            parts.append(f"{role}:{content}")
        raw = "\n".join(parts)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def invalidate_conversation(
        self, conversation_id: str | None, *, db_path: Path | None = None
    ) -> int:
        """Drop every cached entry scoped to `conversation_id`.

        Keys are SHA-256 digests, so the conversation cannot be recovered from
        them -- entries therefore carry their scope alongside the payload and
        are matched on that. `conversation_id=None` is the global opt-in: it
        drops ALL in-memory entries. Returns the number of in-memory entries
        evicted.

        The SQLite exact tier (`l0_exact`) is evicted too, best-effort, in the
        same call: scoped keys are `"{conv}\\x00{norm}"` (see `exact_key`), so a
        scoped clear removes exactly that conversation's rows and a `None`
        clear removes the whole table (including legacy unscoped keys). This
        is what a "clear this chat" has to call -- scoping the key alone only
        stops *future* collisions; without eviction, answers produced before
        the clear keep being served after it.

        `db_path` overrides the exact-tier database (tests); production uses
        the default. SQLite eviction never raises: a missing or unreadable
        cache db must not fail the memory clear that triggered it.
        """
        scope = None if conversation_id is None else str(conversation_id)
        with self._lock:
            if scope is None:
                evicted = len(self._entries)
                self._entries.clear()
            else:
                doomed = [
                    k
                    for k, (_expires, payload) in self._entries.items()
                    if payload.get("_conversation_id") == scope
                ]
                for k in doomed:
                    del self._entries[k]
                evicted = len(doomed)
        _evict_exact_entries(scope, db_path)
        return evicted

    def store(
        self,
        key: str,
        payload: dict[str, Any],
        conversation_id: str | None = None,
    ) -> None:
        """Store a deterministic response in the L0 cache."""
        expires_at = time.monotonic() + self._ttl_seconds if self._ttl_seconds > 0 else float("inf")
        stored = dict(payload)
        if conversation_id is not None:
            stored["_conversation_id"] = str(conversation_id)
        with self._lock:
            self._entries[key] = (expires_at, stored)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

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
            # The scope marker is bookkeeping, not part of the response the
            # caller asked for.
            return {k: v for k, v in payload.items() if k != "_conversation_id"}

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


# === AGENT 1: FOUNDATION ===
@dataclass
class Response:
    content: str
    source: str = "L0"
    latency_ms: float = 0.0
    metadata: dict[str, Any] | None = None


_PATTERN_TABLE: list[tuple[re.Pattern[str], Any]] = [
    (
        re.compile(r"^\s*(hi|hello|hey|good\s+(morning|afternoon|evening))\s*[!.]*\s*$", re.I),
        lambda _m: "Hello! How can I help you?",
    ),
    (
        re.compile(r"^\s*(status|health|ping)\s*[?!.]*\s*$", re.I),
        lambda _m: "Celina OS is online and ready.",
    ),
    (
        re.compile(r"^\s*(what\s+time\s+is\s+it|current\s+time|time)\s*[?!.]*\s*$", re.I),
        lambda _m: f"Current time: {datetime.datetime.now().strftime('%H:%M:%S')}",
    ),
    (
        re.compile(r"^\s*(what\s+date\s+is\s+it|today'?s?\s+date|date)\s*[?!.]*\s*$", re.I),
        lambda _m: f"Today's date: {datetime.date.today().isoformat()}",
    ),
]

_SAFE_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _safe_eval_math(expr: str) -> str | None:
    cleaned = expr.strip()
    if not cleaned or not re.fullmatch(r"[0-9\s\+\-\*\/\%\(\)\.\^]+", cleaned):
        return None
    try:
        import sympy  # type: ignore[import-untyped]

        val = sympy.sympify(cleaned.replace("^", "**"))
        return str(val)
    except Exception:
        pass
    try:
        node = ast.parse(cleaned.replace("^", "**"), mode="eval")

        def _eval(n: ast.AST) -> float:
            if isinstance(n, ast.Expression):
                return _eval(n.body)
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
                return float(n.value)
            if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
                return -_eval(n.operand)
            if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
                return float(_SAFE_OPS[type(n.op)](_eval(n.left), _eval(n.right)))
            raise ValueError("Unsupported AST node")

        res = _eval(node)
        return str(int(res)) if res.is_integer() else str(res)
    except Exception:
        return None


def _default_l0_db() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "celina" / "cache" / "l0_exact.db"


def _evict_exact_entries(conversation_id: str | None, db_path: Path | None = None) -> int:
    """Delete rows from the SQLite exact tier (`l0_exact`).

    Scoped rows have keys of the form `"{conversation_id}\\x00{norm}"` (see
    `exact_key`); because `\\x00` sorts below every other character, all of one
    conversation's keys lie in the range `[conv\\x00, conv\\x01)` -- an exact
    prefix match with no LIKE-wildcard pitfalls (a conversation id containing
    `%`/`_` is safe). `conversation_id=None` deletes the whole table (the
    global opt-in, including legacy unscoped keys, which contain no `\\x00`).

    Best-effort by contract: returns 0 when the db does not exist or cannot be
    opened, and never raises -- cache eviction must not fail the caller.
    """
    target = db_path or _default_l0_db()
    if not target.exists():
        return 0
    try:
        conn = init_production_db(target)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS l0_exact (key TEXT PRIMARY KEY, response TEXT NOT NULL)"
            )
            if conversation_id is None:
                cur = conn.execute("DELETE FROM l0_exact")
            else:
                lo = f"{conversation_id}\x00"
                hi = f"{conversation_id}\x01"
                cur = conn.execute("DELETE FROM l0_exact WHERE key >= ? AND key < ?", (lo, hi))
            conn.commit()
            return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        finally:
            conn.close()
    except Exception:
        return 0


def exact_key(prompt: str, conversation_id: str | None = None) -> str:
    """Key for the SQLite exact tier, scoped to a conversation.

    The exact tier used to key on normalized prompt text alone, and the
    production lookup runs *before* any history read, so the same prompt in a
    new conversation was served the previous conversation's answer. Measured
    before the fix: a row written while serving conv-A answered conv-B with
    source ``L0:exact``.

    ``conversation_id=None`` reproduces the old global key. A NUL separator is
    used because it cannot occur in a conversation id or in normalized text, so
    no (conversation, prompt) pair can collide with a different pair.
    """
    norm = " ".join(prompt.strip().lower().split())
    if conversation_id is None:
        return norm
    return f"{conversation_id}\x00{norm}"


def store_exact(
    prompt: str,
    response: str,
    *,
    conversation_id: str | None = None,
    db_path: Path | None = None,
) -> None:
    target = db_path or _default_l0_db()
    target.parent.mkdir(parents=True, exist_ok=True)
    key = exact_key(prompt, conversation_id)
    conn = init_production_db(target)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS l0_exact (key TEXT PRIMARY KEY, response TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO l0_exact (key, response) VALUES (?, ?)",
            (key, response),
        )
        conn.commit()
    finally:
        conn.close()


def validate_json_schema(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return None
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        return None
    return None


def _log_request(
    *,
    resolved_at: str,
    task_shape: str,
    latency_ms: float,
    db_path: Path | None,
) -> None:
    """Best-effort telemetry write. Never let bookkeeping break the fast path.

    L0 is the <10ms path; a full disk, a read-only home or a bad
    ``telemetry_db_path`` (e.g. a parent that is a file) used to raise straight
    out of ``check()`` and turn a cache hit into a failed request. Telemetry is
    diagnostic -- losing a row is strictly better than failing the query.
    """
    try:
        telemetry.log_request(
            resolved_at=resolved_at,
            task_shape=task_shape,
            router_confidence=1.0,
            latency_ms=latency_ms,
            user_accepted=True,
            db_path=db_path,
        )
    except Exception:  # noqa: BLE001 - see docstring; telemetry must not raise
        pass


def check(
    user_input: str,
    *,
    conversation_id: str | None = None,
    db_path: Path | None = None,
    telemetry_db_path: Path | None = None,
) -> Response | None:
    """Try (a) regex pattern table, (b) SQLite l0_exact, (c) SymPy/math, (d) JSON-schema helper."""
    t0 = time.perf_counter()
    text = str(user_input or "")

    # (a) Regex pattern table
    for pat, fn in _PATTERN_TABLE:
        m = pat.match(text)
        if m:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            _log_request(
                resolved_at="L0",
                task_shape="pattern",
                latency_ms=latency_ms,
                db_path=telemetry_db_path,
            )
            return Response(content=fn(m), source="L0:pattern", latency_ms=latency_ms)

    # (b) Exact-match SQLite cache (l0_exact)
    target = db_path or _default_l0_db()
    if target.exists():
        norm_key = exact_key(text, conversation_id)
        conn = init_production_db(target)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS l0_exact (key TEXT PRIMARY KEY, response TEXT NOT NULL)"
            )
            row = conn.execute(
                "SELECT response FROM l0_exact WHERE key = ?", (norm_key,)
            ).fetchone()
            if row is not None:
                latency_ms = (time.perf_counter() - t0) * 1000.0
                _log_request(
                    resolved_at="L0",
                    task_shape="exact",
                    latency_ms=latency_ms,
                    db_path=telemetry_db_path,
                )
                return Response(content=str(row[0]), source="L0:exact", latency_ms=latency_ms)
        finally:
            conn.close()

    # (c) SymPy / arithmetic evaluation
    math_val = _safe_eval_math(text)
    if math_val is not None:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        _log_request(
            resolved_at="L0",
            task_shape="math",
            latency_ms=latency_ms,
            db_path=telemetry_db_path,
        )
        return Response(content=math_val, source="L0:math", latency_ms=latency_ms)

    # (d) JSON-schema validation helper
    parsed_json = validate_json_schema(text)
    if parsed_json is not None and "schema_validate" in parsed_json:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        _log_request(
            resolved_at="L0",
            task_shape="json_schema",
            latency_ms=latency_ms,
            db_path=telemetry_db_path,
        )
        return Response(
            content=json.dumps({"valid": True, "keys": sorted(parsed_json.keys())}),
            source="L0:json_schema",
            latency_ms=latency_ms,
        )

    return None


# === END AGENT 1: FOUNDATION ===
