"""Theory of Mind inference module (Cognition Bench).

Infers user belief, underlying intent, and knowledge gaps before responding
when a real backend/runner is configured. Without a model, returns all ``None``
values — never fabricates a mental state.
"""

from __future__ import annotations

from typing import Any, Callable

TomBackend = Callable[[str, dict[str, Any]], dict[str, Any]]


class TheoryOfMind:
    """Honest Theory-of-Mind estimator; degrades to all-None when unbacked."""

    def __init__(self, *, backend: TomBackend | None = None) -> None:
        self._backend = backend

    def infer(self, user_input: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return ``{belief, intent, knowledge_gap}`` — all ``None`` without a backend."""
        if self._backend is None or not isinstance(user_input, str) or not user_input.strip():
            return {
                "belief": None,
                "intent": None,
                "knowledge_gap": None,
            }

        ctx = dict(context) if isinstance(context, dict) else {}
        try:
            raw = self._backend(user_input.strip(), ctx) or {}
        except Exception:
            return {
                "belief": None,
                "intent": None,
                "knowledge_gap": None,
            }

        return {
            "belief": str(raw["belief"]) if raw.get("belief") else None,
            "intent": str(raw["intent"]) if raw.get("intent") else None,
            "knowledge_gap": str(raw["knowledge_gap"]) if raw.get("knowledge_gap") else None,
        }


__all__ = ["TheoryOfMind"]
