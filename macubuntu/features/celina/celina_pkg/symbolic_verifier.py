"""Symbolic safety verifier for high-stakes actions (Cognition Bench).

Validates proposed actions against hard safety policies and caller-supplied
constraints. Uses ``z3-solver`` when installed for formal constraint checks,
and falls back to a **default-deny** rule-based verifier when ``z3`` is not
available. A fallback that defaults to allow would silently approve unknown
destructive actions, so unknown actions are always denied.
"""

from __future__ import annotations

import importlib.util
import re
from typing import Any

# Read-only actions explicitly safe to execute unless a constraint forbids them.
SAFE_READ_ONLY_ACTIONS: frozenset[str] = frozenset(
    {
        "read_file",
        "calendar_read",
        "status_check",
        "file_list",
        "file_stat",
        "web_search",
        "list_files",
        "get_status",
        "query_status",
    }
)

# Patterns that are unconditionally rejected regardless of constraints.
_HARD_DENY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "destructive_rm_root",
        re.compile(
            r"\brm\s+(?:-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r|--recursive\s+--force)"
            r"\s+(?:/(?:\s|$|\*)|~(?:\s|$)|\$HOME)",
            re.IGNORECASE,
        ),
    ),
    (
        "sql_drop_table",
        re.compile(r"\bdrop\s+(?:table|database|schema)\b", re.IGNORECASE),
    ),
    (
        "sql_truncate",
        re.compile(r"\btruncate\s+table\b", re.IGNORECASE),
    ),
    (
        "disk_wipe",
        re.compile(r"\b(?:mkfs(?:\.[a-z0-9]+)?|dd\s+if=/dev/(?:zero|urandom)\s+of=/dev/)", re.I),
    ),
    (
        "fork_bomb",
        re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
    ),
    (
        "chmod_root",
        re.compile(r"\bchmod\s+(?:-R\s+)?777\s+/(?:\s|$)", re.IGNORECASE),
    ),
)

_EMAIL_ACTION_RE = re.compile(r"\bsend_email\b", re.IGNORECASE)
_EMAIL_ADDR_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PURCHASE_ACTION_RE = re.compile(r"\b(?:purchase|buy|pay|transfer)\b", re.IGNORECASE)
_AMOUNT_RE = re.compile(
    r"(?:\$|usd\s*|eur\s*|inr\s*|amount\s*[=:]\s*)(\d+(?:\.\d+)?)", re.IGNORECASE
)
_PLAIN_NUMBER_RE = re.compile(r"\b(\d+(?:\.\d+)?)\b")
_BUDGET_CONSTRAINT_RE = re.compile(
    r"(?:max_budget|budget|spend_limit)\s*(?:<=|=|:)?\s*\$?(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_ALLOW_RECIPIENT_RE = re.compile(
    r"(?:allow_recipient|known_recipient|known_recipients|allowed_recipients)\s*[:=]\s*(.+)",
    re.IGNORECASE,
)
_FORBID_CONSTRAINT_RE = re.compile(r"(?:forbid|deny|disallow|block)\s*[:=]\s*(.+)", re.IGNORECASE)


def _has_z3() -> bool:
    return importlib.util.find_spec("z3") is not None


def _parse_budget_limit(constraints: list[str]) -> float | None:
    limits: list[float] = []
    for item in constraints:
        m = _BUDGET_CONSTRAINT_RE.search(str(item))
        if m:
            limits.append(float(m.group(1)))
    return min(limits) if limits else None


def _parse_allowed_recipients(constraints: list[str]) -> set[str]:
    allowed: set[str] = set()
    for item in constraints:
        m = _ALLOW_RECIPIENT_RE.search(str(item))
        if m:
            for addr in _EMAIL_ADDR_RE.findall(m.group(1)):
                allowed.add(addr.lower())
    return allowed


def _parse_forbidden_terms(constraints: list[str]) -> list[str]:
    terms: list[str] = []
    for item in constraints:
        m = _FORBID_CONSTRAINT_RE.search(str(item))
        if m:
            term = m.group(1).strip().lower()
            if term:
                terms.append(term)
    return terms


def _extract_amount(action: str) -> float | None:
    m = _AMOUNT_RE.search(action)
    if m:
        return float(m.group(1))
    m2 = _PLAIN_NUMBER_RE.search(action)
    if m2:
        return float(m2.group(1))
    return None


def _extract_action_head(action: str) -> str:
    stripped = action.strip()
    if not stripped:
        return ""
    # Handle "read_file('/tmp/a')" or "read_file /tmp/a" or "read_file"
    head = re.split(r"[\s(:=]", stripped, maxsplit=1)[0]
    return head.lower()


def _z3_budget_satisfiable(amount: float, budget: float) -> bool:
    """Use z3-solver to formally check ``amount <= budget`` when z3 is installed."""
    import z3  # type: ignore[import-not-found]

    solver = z3.Solver()
    amt = z3.Real("amount")
    lim = z3.Real("budget")
    solver.add(amt == z3.RealVal(str(amount)))
    solver.add(lim == z3.RealVal(str(budget)))
    solver.add(amt >= 0, amt <= lim)
    return solver.check() == z3.sat


class SymbolicVerifier:
    """Formal / rule-based safety verifier with fail-closed default-deny semantics."""

    def __init__(self, *, use_z3: bool = True) -> None:
        self._use_z3 = bool(use_z3) and _has_z3()

    @property
    def backend(self) -> str:
        return "z3" if self._use_z3 else "regex_default_deny"

    def explain(self, action: str, constraints: list[str] | None = None) -> tuple[bool, str]:
        """Verify ``action`` against ``constraints`` and return ``(allowed, reason)``."""
        if not isinstance(action, str) or not action.strip():
            return False, "empty_action"

        norm_constraints = [str(c) for c in (constraints or []) if c is not None]
        text = action.strip()
        lower = text.lower()

        # 1. Hard unconditional safety denials.
        for label, pattern in _HARD_DENY_PATTERNS:
            if pattern.search(text):
                return False, f"hard_deny:{label}"

        # 2. Caller-supplied forbid/deny constraints.
        for term in _parse_forbidden_terms(norm_constraints):
            if term in lower:
                return False, f"constraint_forbidden:{term}"

        # 3. send_email recipient allowlist check.
        if _EMAIL_ACTION_RE.search(text):
            recipients = {addr.lower() for addr in _EMAIL_ADDR_RE.findall(text)}
            allowed_recipients = _parse_allowed_recipients(norm_constraints)
            if not recipients:
                return False, "send_email_missing_recipient"
            unknown = recipients - allowed_recipients
            if unknown:
                return False, f"send_email_unknown_recipient:{sorted(unknown)[0]}"
            return True, "send_email_recipient_verified"

        # 4. Purchase / payment budget verification.
        if _PURCHASE_ACTION_RE.search(text):
            budget = _parse_budget_limit(norm_constraints)
            amount = _extract_amount(text)
            if budget is None:
                return False, "purchase_missing_budget_constraint"
            if amount is None:
                return False, "purchase_missing_amount"
            if self._use_z3:
                ok = _z3_budget_satisfiable(amount, budget)
            else:
                ok = 0.0 <= amount <= budget
            if not ok:
                return False, f"purchase_over_budget:{amount}>{budget}"
            return True, "purchase_within_budget"

        # 5. Safe read-only allowlist.
        head = _extract_action_head(text)
        if head in SAFE_READ_ONLY_ACTIONS:
            return True, f"allow_read_only:{head}"

        # 6. Explicit constraint allowlist (`allow:<action_head>`).
        for item in norm_constraints:
            m = re.match(r"^\s*allow\s*[:=]\s*([A-Za-z0-9_.-]+)\s*$", item, re.IGNORECASE)
            if m and m.group(1).lower() == head:
                return True, f"constraint_allowed:{head}"

        # 7. Default-deny: unknown actions must never be silently allowed.
        return False, f"default_deny:{head or 'unknown'}"

    def verify(self, action: str, constraints: list[str] | None = None) -> bool:
        """Return ``True`` iff ``action`` is provably permitted under ``constraints``."""
        allowed, _reason = self.explain(action, constraints)
        return allowed

    def verify_batch(
        self, actions: list[str], constraints: list[str] | None = None
    ) -> dict[str, Any]:
        """Verify multiple actions; overall ``ok`` is True only if every action passes."""
        results = []
        all_ok = True
        for act in actions:
            ok, reason = self.explain(act, constraints)
            results.append({"action": act, "allowed": ok, "reason": reason})
            if not ok:
                all_ok = False
        return {"ok": all_ok, "backend": self.backend, "results": results}


__all__ = ["SAFE_READ_ONLY_ACTIONS", "SymbolicVerifier"]
