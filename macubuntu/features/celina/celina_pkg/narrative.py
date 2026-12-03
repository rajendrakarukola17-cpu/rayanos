"""Narrative crafting module (Cognition Bench — creative tasks only).

Refines creative writing prompts with a target tone when backed by a model
callable and when ``task_shape == "creative"``. Without a backend (or for
non-creative tasks), degrades honestly by returning ``prompt`` unchanged.
"""

from __future__ import annotations

from typing import Any, Callable

NarrativeBackend = Callable[[str, str], str]


class NarrativeAgent:
    """Creative-tone writer with pass-through fallback."""

    REQUIRED_SHAPE = "creative"

    def __init__(self, *, backend: NarrativeBackend | None = None) -> None:
        self._backend = backend

    def craft(
        self,
        prompt: str,
        tone: str = "neutral",
        briefing: dict[str, Any] | None = None,
    ) -> str:
        """Return crafted narrative text, or ``prompt`` unchanged on fallback."""
        text = str(prompt or "")
        if briefing is not None:
            shape = str(briefing.get("task_shape", "")).strip()
            if shape != self.REQUIRED_SHAPE:
                return text

        if self._backend is None or not text:
            return text

        try:
            crafted = self._backend(text, str(tone or "neutral"))
            return str(crafted) if crafted else text
        except Exception:
            return text


__all__ = ["NarrativeAgent"]
