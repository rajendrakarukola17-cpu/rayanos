"""Celina AI — Capabilities #12 & #16:
12. OpenTelemetry-Compatible Distributed Tracing (`CelinaTracer`, `SpanContext`)
- W3C TraceContext (`trace_id` 32-hex, `span_id` 16-hex, `parent_span_id`)
- Every autonomous run emits a trace; every tool call is a span with
redacted inputs/outputs, duration_ms, tokens, cost_usd, and policy status
- Optional OpenTelemetry SDK bridge when `opentelemetry` is installed
16. Durable Traces & `/why` Receipts Across Restart (`traces.db` SQLite WAL)
- Persists traces, spans, `/why` receipts, and durable evidence mirror in
`~/.local/share/celina/traces.db` (WAL + busy_timeout=5000 + 0600) so full
execution history survives daemon crashes and restarts cleanly.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import config, privacy, sqlite_utils

try:
    from opentelemetry import trace as _otel_trace  # type: ignore[import-not-found]
except Exception:
    _otel_trace = None


def new_trace_id() -> str:
    return secrets.token_hex(16)  # 32-hex W3C trace_id


def new_span_id() -> str:
    return secrets.token_hex(8)  # 16-hex W3C span_id


@dataclasses.dataclass
class SpanRecord:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: str  # internal | tool | planner | router | saga | bus
    start_ns: int
    end_ns: int = 0
    duration_ms: float = 0.0
    status: str = "ok"
    inputs: dict[str, Any] = dataclasses.field(default_factory=dict)
    outputs: dict[str, Any] = dataclasses.field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    attributes: dict[str, Any] = dataclasses.field(default_factory=dict)

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[str(key)] = value

    def set_io(
        self, *, inputs: dict[str, Any] | None = None, outputs: dict[str, Any] | None = None
    ) -> None:
        if inputs is not None:
            self.inputs = dict(inputs)
        if outputs is not None:
            self.outputs = dict(outputs)

    def set_usage(self, *, tokens_in: int = 0, tokens_out: int = 0, cost_usd: float = 0.0) -> None:
        self.tokens_in = int(tokens_in)
        self.tokens_out = int(tokens_out)
        self.cost_usd = float(cost_usd)


class DurableTraceStore:
    """Thread-safe SQLite WAL backend storing traces, spans, `/why` receipts, and durable evidence."""

    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path is not None else (config.BASE_DIR / "traces.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=10.0)
        self._conn.row_factory = sqlite3.Row
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    root_name TEXT NOT NULL,
                    root_goal_id TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running',
                    total_cost_usd REAL NOT NULL DEFAULT 0.0,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_traces_started ON traces (started_at DESC);

                CREATE TABLE IF NOT EXISTS spans (
                    span_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    parent_span_id TEXT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    start_ns INTEGER NOT NULL,
                    end_ns INTEGER NOT NULL,
                    duration_ms REAL NOT NULL,
                    status TEXT NOT NULL,
                    inputs_json TEXT NOT NULL DEFAULT '{}',
                    outputs_json TEXT NOT NULL DEFAULT '{}',
                    tokens_in INTEGER NOT NULL DEFAULT 0,
                    tokens_out INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    attrs_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_spans_trace ON spans (trace_id, start_ns ASC);

                CREATE TABLE IF NOT EXISTS why_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL DEFAULT '',
                    request_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    prompt_preview TEXT NOT NULL,
                    gear TEXT NOT NULL,
                    source TEXT NOT NULL,
                    receipt_text TEXT NOT NULL,
                    receipt_hash TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_why_created ON why_receipts (created_at DESC);

                CREATE TABLE IF NOT EXISTS evidence_durable (
                    seq INTEGER PRIMARY KEY,
                    entry_hash TEXT NOT NULL UNIQUE,
                    prev_hash TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    event_type TEXT NOT NULL DEFAULT 'tool_execution',
                    tool_name TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    root_goal_id TEXT NOT NULL DEFAULT '',
                    task_id TEXT NOT NULL DEFAULT '',
                    trace_id TEXT NOT NULL DEFAULT '',
                    record_json TEXT NOT NULL
                );
                """,
            )
            self._conn.commit()

    def _redact_json(self, obj: dict[str, Any]) -> str:
        # Redact FIRST, then truncate — a secret straddling the 2000-char
        # boundary would otherwise be partially exposed in plaintext.
        raw = json.dumps(obj or {}, sort_keys=True, default=str)
        redacted, _ = privacy.RedactionVault().redact(raw)
        return redacted[:2000]

    def start_trace(
        self,
        root_name: str,
        *,
        trace_id: str | None = None,
        root_goal_id: str = "",
        meta: dict[str, Any] | None = None,
    ) -> str:
        tid = trace_id or new_trace_id()
        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO traces (trace_id, root_name, root_goal_id, started_at, status, meta_json)
                VALUES (?, ?, ?, ?, 'running', ?)
                """,
                (tid, root_name, root_goal_id, now, self._redact_json(meta or {})),
            )
            self._conn.commit()
        return tid

    def finish_trace(self, trace_id: str, *, status: str = "ok") -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0.0) AS total_cost FROM spans WHERE trace_id = ?",
                (trace_id,),
            ).fetchone()
            total_cost = float(row["total_cost"]) if row else 0.0
            self._conn.execute(
                "UPDATE traces SET ended_at = ?, status = ?, total_cost_usd = ? WHERE trace_id = ?",
                (now, status, total_cost, trace_id),
            )
            self._conn.commit()

    def record_span(self, span: SpanRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO spans (
                    span_id, trace_id, parent_span_id, name, kind, start_ns, end_ns,
                    duration_ms, status, inputs_json, outputs_json,
                    tokens_in, tokens_out, cost_usd, attrs_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    span.span_id,
                    span.trace_id,
                    span.parent_span_id,
                    span.name,
                    span.kind,
                    int(span.start_ns),
                    int(span.end_ns),
                    round(float(span.duration_ms), 3),
                    span.status,
                    self._redact_json(span.inputs),
                    self._redact_json(span.outputs),
                    int(span.tokens_in),
                    int(span.tokens_out),
                    float(span.cost_usd),
                    self._redact_json(span.attributes),
                ),
            )
            self._conn.commit()

    def save_why_receipt(
        self,
        *,
        trace_id: str,
        prompt_preview: str,
        gear: str,
        source: str,
        receipt_text: str,
        receipt_hash: str,
        request_id: str | None = None,
    ) -> str:
        """Persist a `/why` receipt.

        `request_id` is the RY-06 correlation id. It defaults to whatever is
        bound in the calling context so existing callers start emitting it
        without an edit, but an explicit value always wins. It is stored
        alongside -- not instead of -- the telemetry `trace_id`, because the two
        answer different questions: the trace says where the span went, the
        request says which user request it belonged to.
        """
        if request_id is None:
            try:
                from . import events

                request_id = events.current_request_id() or ""
            except Exception:  # noqa: BLE001 - telemetry must not fail a receipt
                request_id = ""
        request_id = str(request_id or "")
        rid = f"why_{secrets.token_hex(8)}"
        now = datetime.now(UTC).isoformat()
        redacted_txt, _ = privacy.RedactionVault().redact(receipt_text or "")
        redacted_prev, _ = privacy.RedactionVault().redact(prompt_preview or "")
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO why_receipts (
                    receipt_id, trace_id, request_id, created_at, prompt_preview,
                    gear, source, receipt_text, receipt_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    trace_id,
                    request_id,
                    now,
                    redacted_prev[:160],
                    gear,
                    source,
                    redacted_txt[:4000],
                    receipt_hash,
                ),
            )
            self._conn.commit()
        return rid

    def mirror_evidence_record(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO evidence_durable (
                    seq, entry_hash, prev_hash, timestamp_utc, event_type,
                    tool_name, outcome, root_goal_id, task_id, trace_id, record_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(record.get("seq", 0)),
                    str(record.get("entry_hash", "")),
                    str(record.get("prev_hash", "")),
                    str(record.get("timestamp_utc", "")),
                    str(record.get("event_type", "tool_execution")),
                    str(record.get("tool", "")),
                    str(record.get("outcome", "")),
                    str(record.get("root_goal_id", "")),
                    str(record.get("task_id", "")),
                    str(record.get("trace_id", "")),
                    json.dumps(record, sort_keys=True),
                ),
            )
            self._conn.commit()

    def get_trace(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            t_row = self._conn.execute(
                "SELECT * FROM traces WHERE trace_id = ?", (trace_id,)
            ).fetchone()
            if not t_row:
                return None
            spans = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT * FROM spans WHERE trace_id = ? ORDER BY start_ns ASC",
                    (trace_id,),
                ).fetchall()
            ]
            receipts = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT * FROM why_receipts WHERE trace_id = ? ORDER BY created_at ASC",
                    (trace_id,),
                ).fetchall()
            ]
        return {"trace": dict(t_row), "spans": spans, "why_receipts": receipts}

    def list_traces(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM traces ORDER BY started_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_why_receipts(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM why_receipts ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_durable_evidence(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM evidence_durable").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class CelinaTracer:
    """OpenTelemetry-compatible distributed tracer backed by DurableTraceStore (`traces.db`)."""

    def __init__(self, store: DurableTraceStore | None = None):
        self.store = store or DurableTraceStore()
        self._otel = _otel_trace.get_tracer("celina.os") if _otel_trace is not None else None
        self._tls = threading.local()

    def current_trace_id(self) -> str:
        stack = getattr(self._tls, "span_stack", None)
        return stack[-1].trace_id if stack else ""

    def current_span_id(self) -> str | None:
        stack = getattr(self._tls, "span_stack", None)
        return stack[-1].span_id if stack else None

    @contextlib.contextmanager
    def start_span(
        self,
        name: str,
        *,
        kind: str = "internal",
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        root_goal_id: str = "",
        inputs: dict[str, Any] | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[SpanRecord]:
        stack: list[SpanRecord] = getattr(self._tls, "span_stack", [])
        if not hasattr(self._tls, "span_stack"):
            self._tls.span_stack = stack

        is_root = not stack and trace_id is None
        eff_trace_id = trace_id or (stack[-1].trace_id if stack else new_trace_id())
        eff_parent = (
            parent_span_id if parent_span_id is not None else (stack[-1].span_id if stack else None)
        )

        if is_root or not stack:
            self.store.start_trace(
                name, trace_id=eff_trace_id, root_goal_id=root_goal_id, meta=attributes
            )

        span = SpanRecord(
            trace_id=eff_trace_id,
            span_id=new_span_id(),
            parent_span_id=eff_parent,
            name=name,
            kind=kind,
            start_ns=time.time_ns(),
            inputs=dict(inputs or {}),
            attributes=dict(attributes or {}),
        )
        stack.append(span)

        otel_cm = (
            self._otel.start_as_current_span(name)
            if self._otel is not None
            else contextlib.nullcontext()
        )
        try:
            with otel_cm:
                yield span
        except Exception as exc:
            span.status = f"error:{type(exc).__name__}"
            span.set_attribute("error.message", str(exc)[:240])
            raise
        finally:
            span.end_ns = time.time_ns()
            span.duration_ms = max(0.0, (span.end_ns - span.start_ns) / 1_000_000.0)
            stack.pop()
            self.store.record_span(span)
            if is_root:
                self.store.finish_trace(eff_trace_id, status=span.status)


_DEFAULT_TRACER: CelinaTracer | None = None


def get_tracer() -> CelinaTracer:
    global _DEFAULT_TRACER
    if _DEFAULT_TRACER is None:
        _DEFAULT_TRACER = CelinaTracer()
    return _DEFAULT_TRACER


# === AGENT 1: FOUNDATION ===
_REQUEST_LOG_LOCK = threading.Lock()


def _default_request_log_db() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "celina" / "telemetry" / "request_log.db"


def _ensure_request_log_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS request_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            resolved_at TEXT NOT NULL,
            task_shape TEXT NOT NULL,
            router_confidence REAL NOT NULL,
            latency_ms REAL NOT NULL,
            user_accepted INTEGER NOT NULL,
            escalation_reason TEXT DEFAULT NULL,
            request_id TEXT NOT NULL DEFAULT ''
        )
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(request_log)").fetchall()}
    if "escalation_reason" not in cols:
        conn.execute("ALTER TABLE request_log ADD COLUMN escalation_reason TEXT DEFAULT NULL")
    # RY-06: the row must name the request it came from. Default '' so every
    # pre-existing row stays valid -- those rows have no id to recover.
    if "request_id" not in cols:
        conn.execute("ALTER TABLE request_log ADD COLUMN request_id TEXT NOT NULL DEFAULT ''")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_request_log_request ON request_log (request_id)"
            " WHERE request_id != ''"
        )

    # why_receipts.request_id (RY-06). Nullable-by-default so every pre-existing
    # row stays valid: a receipt written before this migration has no request
    # id to recover, and inventing one would be worse than leaving it empty.
    receipt_cols = {row[1] for row in conn.execute("PRAGMA table_info(why_receipts)").fetchall()}
    if receipt_cols and "request_id" not in receipt_cols:
        conn.execute("ALTER TABLE why_receipts ADD COLUMN request_id TEXT NOT NULL DEFAULT ''")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_why_request ON why_receipts (request_id)"
            " WHERE request_id != ''"
        )


def log_request(
    resolved_at: str,
    task_shape: str = "general",
    router_confidence: float = 1.0,
    latency_ms: float = 0.0,
    user_accepted: bool = True,
    escalation_reason: str | None = None,
    *,
    db_path: Path | None = None,
    request_id: str | None = None,
) -> None:
    """Write one per-request telemetry row to SQLite table `request_log`.

    `request_id` is the RY-06 correlation id and defaults to the one bound in
    the calling context, so existing callers start stamping rows without an
    edit. The connection goes through `sqlite_utils.init_production_db` so this
    writer gets WAL and a busy timeout like the rest of the database layer --
    it used a bare `sqlite3.connect` before, which is exactly the contention
    the SQLite audit flagged.
    """
    if request_id is None:
        try:
            from . import events

            request_id = events.current_request_id() or ""
        except Exception:  # noqa: BLE001 - telemetry must never fail a request
            request_id = ""
    target = db_path or _default_request_log_db()
    with _REQUEST_LOG_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite_utils.init_production_db(str(target))
        try:
            _ensure_request_log_table(conn)
            conn.execute(
                """
                INSERT INTO request_log
                    (ts, resolved_at, task_shape, router_confidence, latency_ms,
                     user_accepted, escalation_reason, request_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    str(resolved_at),
                    str(task_shape),
                    float(router_confidence),
                    float(latency_ms),
                    1 if user_accepted else 0,
                    escalation_reason,
                    str(request_id or ""),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def weekly_rollup(
    *,
    days: int = 7,
    db_path: Path | None = None,
) -> dict[str, float]:
    """Compute local_resolution_rate (L0/L1/L3) and local_quality over the last `days`."""
    target = db_path or _default_request_log_db()
    if not target.exists():
        return {"local_resolution_rate": 0.0, "local_quality": 0.0}
    cutoff = time.time() - (max(1, int(days)) * 86400.0)
    with _REQUEST_LOG_LOCK:
        conn = sqlite3.connect(str(target))
        try:
            _ensure_request_log_table(conn)
            rows = conn.execute(
                "SELECT resolved_at, user_accepted FROM request_log WHERE ts >= ?",
                (cutoff,),
            ).fetchall()
        finally:
            conn.close()
    total = len(rows)
    if total == 0:
        return {"local_resolution_rate": 0.0, "local_quality": 0.0}
    local_rows = [r for r in rows if str(r[0]) in {"L0", "L1", "L3"}]
    local_resolution_rate = len(local_rows) / total
    local_quality = (
        sum(1 for r in local_rows if int(r[1]) == 1) / len(local_rows) if local_rows else 0.0
    )
    return {
        "local_resolution_rate": float(local_resolution_rate),
        "local_quality": float(local_quality),
    }


def get_trend(days: int = 30, *, db_path: Path | None = None) -> dict[str, Any]:
    """Summarize request_log by UTC calendar day without creating a database.

    Older databases without an escalation_reason column report no reasons.
    """
    import math

    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
        raise ValueError("days must be an integer between 1 and 3650")
    today = datetime.now(UTC).date()
    dates = [(today - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    result: dict[str, Any] = {
        "dates": dates,
        "local_resolution_rate": [0.0] * days,
        "local_quality": [0.0] * days,
        "router_confidence_histogram": {},
        "escalation_reasons": {},
        "avg_latency_by_tier": {},
    }
    target = db_path or _default_request_log_db()
    if not target.is_file():
        return result
    start = datetime.fromisoformat(dates[0]).replace(tzinfo=UTC).timestamp()
    end = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=UTC).timestamp()
    with _REQUEST_LOG_LOCK:
        conn = sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            try:
                cols = {row[1] for row in conn.execute("PRAGMA table_info(request_log)").fetchall()}
                # Two literal queries instead of interpolating a column name.
                # `reason_expr` was only ever "escalation_reason" or "NULL", so
                # nothing could actually be injected -- but an f-string into SQL
                # is exactly the shape B608 exists to flag, and a security gate
                # that has to reason about whether a given f-string is safe will
                # eventually get one of them wrong. Choosing the statement
                # instead of a fragment removes the question.
                if "escalation_reason" in cols:
                    sql = (
                        "SELECT ts, resolved_at, router_confidence, latency_ms, "
                        "user_accepted, escalation_reason "
                        "FROM request_log WHERE ts >= ? AND ts < ?"
                    )
                else:
                    sql = (
                        "SELECT ts, resolved_at, router_confidence, latency_ms, "
                        "user_accepted, NULL "
                        "FROM request_log WHERE ts >= ? AND ts < ?"
                    )
                rows = conn.execute(sql, (start, end)).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table: request_log" not in str(exc):
                    raise
                return result
        finally:
            conn.close()
    day_stats = {date: [0, 0, 0] for date in dates}
    tier_stats: dict[str, list[float]] = {}
    histogram: dict[float, int] = {}
    escalation_reasons: dict[str, int] = {}
    for ts, tier, confidence, latency, accepted, reason in rows:
        date = datetime.fromtimestamp(ts, UTC).date().isoformat()
        stats = day_stats[date]
        stats[0] += 1
        if str(tier) in {"L0", "L1", "L3"}:
            stats[1] += 1
            stats[2] += int(bool(accepted))
        elif str(tier) == "L4" and reason:
            key = str(reason)
            escalation_reasons[key] = escalation_reasons.get(key, 0) + 1
        if confidence is not None and math.isfinite(float(confidence)):
            bucket = min(9, max(0, int(float(confidence) * 10))) / 10
            histogram[bucket] = histogram.get(bucket, 0) + 1
        if latency is not None and math.isfinite(float(latency)):
            total = tier_stats.setdefault(str(tier), [0.0, 0.0])
            total[0] += float(latency)
            total[1] += 1
    for i, date in enumerate(dates):
        total, local, accepted = day_stats[date]
        result["local_resolution_rate"][i] = local / total if total else 0.0
        result["local_quality"][i] = accepted / local if local else 0.0
    result["router_confidence_histogram"] = histogram
    result["escalation_reasons"] = escalation_reasons
    result["avg_latency_by_tier"] = {
        tier: total / count for tier, (total, count) in tier_stats.items()
    }
    return result


# === END AGENT 1: FOUNDATION ===


# === AGENT 2: GEAR 0 (additive — log_request signature unchanged) ===

_GEAR0_EVENT_TYPES = ("L1_hit", "L1_miss", "router_confidence", "backend_status")


def log_event(
    event_type: str, payload: dict[str, Any] | None = None, *, db_path: Path | None = None
) -> None:
    """Append a Gear 0 decision-layer event (L1_hit / L1_miss / router_confidence).

    Stored in a `gear0_events` table in the same request_log.db used by
    log_request. Unknown event types are ignored (never raises).
    """
    if event_type not in _GEAR0_EVENT_TYPES:
        return
    target = db_path or _default_request_log_db()
    try:
        with _REQUEST_LOG_LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(target))
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gear0_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        event_type TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO gear0_events (ts, event_type, payload_json) VALUES (?, ?, ?)",
                    (time.time(), event_type, json.dumps(payload or {}, default=str)),
                )
                conn.commit()
            finally:
                conn.close()
    except Exception:
        pass  # telemetry must never break the request path


class OTLPJsonExporter:
    """agentlog-ai / Traccia compatible local OTLP HTTP/JSON span exporter.
    Strict security invariant: only permits loopback collector endpoints
    (`127.0.0.1` / `localhost` / `::1`) so traces & prompts never exfiltrate.
    Fails soft if no collector is running (SQLite WAL `traces.db` remains authoritative).
    """

    def __init__(self, endpoint: str = "http://127.0.0.1:4318/v1/traces", *, timeout: float = 1.5):
        import urllib.parse

        parsed = urllib.parse.urlparse(str(endpoint or "").strip())
        host = (parsed.hostname or "").strip().lower()
        if parsed.scheme not in {"http", "https"} or host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                f"OTLP endpoint '{endpoint}' must be loopback-only (127.0.0.1/localhost)."
            )
        self.endpoint = str(endpoint)
        self.timeout = float(timeout)

    def format_otlp_payload(
        self, span: SpanRecord, *, service_name: str = "celina-autonomy"
    ) -> dict[str, Any]:
        attrs = [
            {"key": str(k), "value": {"stringValue": str(v)}}
            for k, v in (span.attributes or {}).items()
        ]
        attrs.extend(
            [
                {"key": "gen_ai.usage.input_tokens", "value": {"intValue": int(span.tokens_in)}},
                {"key": "gen_ai.usage.output_tokens", "value": {"intValue": int(span.tokens_out)}},
                {"key": "traccia.cost_usd", "value": {"doubleValue": float(span.cost_usd)}},
            ],
        )
        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": service_name}}
                        ],
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "celina.telemetry", "version": "4.4.0"},
                            "spans": [
                                {
                                    "traceId": span.trace_id,
                                    "spanId": span.span_id,
                                    "parentSpanId": span.parent_span_id or "",
                                    "name": span.name,
                                    "startTimeUnixNano": str(span.start_ns),
                                    "endTimeUnixNano": str(span.end_ns or span.start_ns),
                                    "attributes": attrs,
                                    "status": {
                                        "code": 1 if span.status == "ok" else 2,
                                        "message": span.status,
                                    },
                                },
                            ],
                        },
                    ],
                },
            ],
        }

    def export_span(self, span: SpanRecord, *, session: Any = None) -> bool:
        import requests as _req

        payload = self.format_otlp_payload(span)
        client = session if session is not None else _req
        try:
            resp = client.post(self.endpoint, json=payload, timeout=self.timeout)
            return 200 <= int(getattr(resp, "status_code", 500)) < 300
        except Exception:
            return False


def agent_span(
    name: str,
    *,
    tracer_getter: Callable[[], CelinaTracer | None] | None = None,
    self_attr: str | None = None,
    governance_tier: str = "internal",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """agentlog-ai / Traccia style decorator (`@agent_span(name="router")`).
    Wraps any agent/router/engine callable with automatic W3C span recording,
    governance attributes, and error capture on the durable SQLite WAL backend.
    If `self_attr` is provided (e.g. `"tracer"`), resolves the tracer from the
    bound instance (`getattr(self, self_attr, None)`) and skips tracing cleanly
    when the instance explicitly disables telemetry (`None`).
    """
    import functools

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def _wrapper(*args: Any, **kwargs: Any) -> Any:
            tr: CelinaTracer | None = None
            if tracer_getter is not None:
                tr = tracer_getter()
            elif self_attr is not None and args:
                tr = getattr(args[0], self_attr, None)
            else:
                tr = get_tracer()
            if tr is None:
                return fn(*args, **kwargs)
            with tr.start_span(
                f"agent.{name}",
                kind="agent",
                attributes={
                    "agentlog.agent_name": name,
                    "traccia.governance_tier": governance_tier,
                },
            ) as sp:
                res = fn(*args, **kwargs)
                sp.set_attribute("agentlog.completed", True)
                return res

        return _wrapper

    return _decorator
