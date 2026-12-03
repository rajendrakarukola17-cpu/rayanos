"""Nightly self-improvement daemon (Cognition Bench, 2-4 AM window only).

Reads ``request_log`` entries, detects repeat failures, proposes skill rewrites,
and gates every proposal through a synthetic safety check. Strictly refuses to
run outside the 02:00-03:59 local maintenance window so it never interferes
with interactive business-hours usage.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

SafetyTestFn = Callable[["Change"], bool]


@dataclass
class Change:
    """One proposed nightly skill rewrite evaluated against safety tests."""

    skill_name: str
    reason: str
    proposed_diff: str
    failure_count: int
    safety_passed: bool


class EvolutionDaemon:
    """Nightly repeat-failure analyzer and safety-gated skill proposer."""

    ALLOWED_HOURS: frozenset[int] = frozenset({2, 3})

    def __init__(
        self,
        *,
        request_log_path: Path | None = None,
        min_failures: int = 3,
        safety_test_fn: SafetyTestFn | None = None,
    ) -> None:
        self.request_log_path = request_log_path
        self.min_failures = max(1, int(min_failures))
        self._safety_test_fn = safety_test_fn

    def _read_entries(self, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        if entries is not None:
            return list(entries)
        if self.request_log_path is None or not self.request_log_path.is_file():
            return []
        loaded: list[dict[str, Any]] = []
        for raw in self.request_log_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    loaded.append(obj)
            except json.JSONDecodeError:
                continue
        return loaded

    def _run_safety_gate(self, candidate: Change) -> bool:
        if self._safety_test_fn is not None:
            try:
                return bool(self._safety_test_fn(candidate))
            except Exception as exc:
                log.warning("evolution safety gate raised for %s: %s", candidate.skill_name, exc)
                return False
        # Default synthetic sanity gate: reject empty or destructive proposals.
        diff_lower = candidate.proposed_diff.lower()
        if not diff_lower.strip():
            return False
        for forbidden in ("rm -rf", "drop table", "eval(", "exec("):
            if forbidden in diff_lower:
                return False
        return True

    def run_nightly(
        self,
        *,
        now: datetime | None = None,
        entries: list[dict[str, Any]] | None = None,
    ) -> list[Change]:
        """Run nightly analysis strictly within hours ``{2, 3}`` (02:00-03:59)."""
        current = now or datetime.now()
        if current.hour not in self.ALLOWED_HOURS:
            log.info(
                "evolution_daemon: skipping outside nightly window (hour=%d, allowed=%s)",
                current.hour,
                sorted(self.ALLOWED_HOURS),
            )
            return []

        records = self._read_entries(entries)
        failure_counts: Counter[str] = Counter()
        sample_error: dict[str, str] = {}
        for rec in records:
            status = str(rec.get("status", "")).lower()
            if status in {"error", "failed", "fail", "timeout"} or rec.get("error"):
                skill = str(rec.get("skill") or rec.get("tool") or rec.get("intent") or "unknown")
                failure_counts[skill] += 1
                sample_error.setdefault(skill, str(rec.get("error") or status))

        approved: list[Change] = []
        for skill, count in sorted(failure_counts.items()):
            if count < self.min_failures:
                continue
            reason = f"repeat_failures({count}): {sample_error.get(skill, 'error')}"
            proposal = Change(
                skill_name=skill,
                reason=reason,
                proposed_diff=f"# Harden skill '{skill}' against {sample_error.get(skill, 'error')}",
                failure_count=count,
                safety_passed=False,
            )
            proposal.safety_passed = self._run_safety_gate(proposal)
            if proposal.safety_passed:
                approved.append(proposal)
        return approved

    def schedule(self) -> Any | None:
        """Schedule nightly execution via APScheduler when installed; else return None."""
        try:
            from apscheduler.schedulers.background import (  # type: ignore[import-not-found]
                BackgroundScheduler,
            )
        except Exception:
            log.info("evolution_daemon: apscheduler not installed; nightly schedule inactive")
            return None

        scheduler = BackgroundScheduler()
        scheduler.add_job(
            self.run_nightly, "cron", hour=2, minute=15, id="celina_evolution_nightly"
        )
        return scheduler


__all__ = ["Change", "EvolutionDaemon"]
