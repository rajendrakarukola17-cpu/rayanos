"""Embodied GUI coordination module (Cognition Bench — default DISABLED).

Executes grounded desktop/GUI steps strictly when BOTH guards hold:
1. ``briefing["task_shape"] == "gui_automation"``
2. ``CELINA_EMBODIED=1`` is explicitly set in the environment.

Without both guards, ``execute()`` refuses immediately with a structured error.
"""

from __future__ import annotations

import os
from typing import Any, Callable

StepExecutor = Callable[[dict[str, Any]], dict[str, Any]]


class EmbodiedCoordinator:
    """Default-disabled GUI step coordinator with explicit opt-in guard."""

    ENV_FLAG = "CELINA_EMBODIED"
    REQUIRED_SHAPE = "gui_automation"

    def __init__(self, *, executor: StepExecutor | None = None) -> None:
        self._executor = executor

    @classmethod
    def is_enabled(cls) -> bool:
        return os.environ.get(cls.ENV_FLAG, "").strip() == "1"

    def execute(
        self,
        step: dict[str, Any],
        briefing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute one GUI step, returning ``{success, screenshot_after, error}``."""
        if not self.is_enabled():
            return {
                "success": False,
                "screenshot_after": None,
                "error": "embodied_disabled",
            }

        source = briefing if isinstance(briefing, dict) else step
        shape = str((source or {}).get("task_shape", "")).strip()
        if shape != self.REQUIRED_SHAPE:
            return {
                "success": False,
                "screenshot_after": None,
                "error": f"wrong_task_shape:{shape or 'missing'}",
            }

        if not isinstance(step, dict) or not step:
            return {
                "success": False,
                "screenshot_after": None,
                "error": "invalid_step",
            }

        if self._executor is None:
            return {
                "success": False,
                "screenshot_after": None,
                "error": "no_gui_backend_attached",
            }

        try:
            raw = self._executor(step) or {}
            return {
                "success": bool(raw.get("success", False)),
                "screenshot_after": raw.get("screenshot_after"),
                "error": raw.get("error"),
            }
        except Exception as exc:
            return {
                "success": False,
                "screenshot_after": None,
                "error": f"executor_error:{type(exc).__name__}",
            }


__all__ = ["EmbodiedCoordinator"]
