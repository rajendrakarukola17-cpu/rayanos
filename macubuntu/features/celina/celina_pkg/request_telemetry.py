"""Per-request telemetry logger for Celina (JSONL + bounded in-memory ring)."""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any


def _default_log_path() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "celina" / "telemetry" / "requests.jsonl"


class RequestTelemetryLogger:
    """Thread-safe per-request telemetry logger."""

    def __init__(
        self,
        log_path: Path | None = None,
        max_memory_records: int = 256,
    ) -> None:
        self._log_path = log_path or _default_log_path()
        self._lock = threading.Lock()
        self._recent: deque[dict[str, Any]] = deque(maxlen=max(1, int(max_memory_records)))

    def log_request(
        self,
        *,
        request_id: str,
        backend: str,
        model: str,
        gear: str,
        cache_hit: bool,
        latency_ms: float,
        tokens_in: int = 0,
        tokens_out: int = 0,
        status: str = "ok",
        error: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "ts": time.time(),
            "request_id": request_id,
            "backend": backend,
            "model": model,
            "gear": gear,
            "cache_hit": bool(cache_hit),
            "latency_ms": round(float(latency_ms), 3),
            "tokens_in": int(tokens_in),
            "tokens_out": int(tokens_out),
            "status": status,
        }
        if error:
            record["error"] = str(error)
        if extra:
            record["extra"] = dict(extra)

        with self._lock:
            self._recent.append(record)
            try:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError:
                # Telemetry must never break inference
                pass
        return record

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._recent)
        return items[-max(1, int(limit)) :]


_DEFAULT_TELEMETRY: RequestTelemetryLogger | None = None


def get_request_telemetry() -> RequestTelemetryLogger:
    global _DEFAULT_TELEMETRY
    if _DEFAULT_TELEMETRY is None:
        _DEFAULT_TELEMETRY = RequestTelemetryLogger()
    return _DEFAULT_TELEMETRY
