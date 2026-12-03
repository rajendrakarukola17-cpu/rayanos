"""ReAcTree goal-decomposition planner (Cognition Bench).

Builds a pure, side-effect-free decomposition tree from a structured briefing.
Does NOT execute tools or call LLMs — MetaOrchestrator inspects and validates
the tree (via WorldModel and SymbolicVerifier) before any step runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Shapes that map cleanly to a known specialist or fast worker.
_SHAPE_TO_ASSIGNEE: dict[str, str] = {
    "coding": "coder",
    "debug": "debugger",
    "math": "math",
    "data": "sql",
    "vision": "vision",
    "ocr": "ocr",
    "translate": "translate",
    "translate_short": "gear05",
    "short_gen": "gear05",
    "single_tool": "gear05",
    "extract": "extract",
    "json": "json",
    "safety": "safety",
    "gui_automation": "embodied",
    "creative": "narrative",
}

_STEP_SPLIT_RE = re.compile(r"(?:\s*(?:;|->|=>|\band then\b|\bthen\b|\n+)\s*)", re.IGNORECASE)
_NUMBERED_PREFIX_RE = re.compile(r"^\s*(?:\d+[.)]\s*|[-*]\s*)")


@dataclass
class TreeNode:
    """One node in a ReAcTree decomposition plan."""

    subgoal: str
    assignee: str
    children: list[TreeNode] = field(default_factory=list)
    status: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        return {
            "subgoal": self.subgoal,
            "assignee": self.assignee,
            "children": [c.to_dict() for c in self.children],
            "status": self.status,
        }


def _infer_assignee(step_text: str, task_shape: str, specialist_hint: str | None) -> str:
    low = step_text.lower()
    if any(k in low for k in ("traceback", "stack trace", "debug", "fix bug")):
        return "debugger"
    if any(k in low for k in ("sql", "select ", "query table", "database")):
        return "sql"
    if any(k in low for k in ("python", "code", "implement", "refactor", "function")):
        return "coder"
    if any(k in low for k in ("calculate", "integral", "equation", "prove", "solve")):
        return "math"
    if any(k in low for k in ("translate", "translation")):
        return "translate"
    if any(k in low for k in ("extract", "parse json", "structured json")):
        return "extract"
    if any(k in low for k in ("read_file", "status_check", "calendar_read", "check status")):
        return "gear05"
    if specialist_hint and specialist_hint not in {"chat", "general", "none"}:
        return specialist_hint
    return _SHAPE_TO_ASSIGNEE.get(task_shape, "main_brain")


class ReAcTree:
    """Pure decomposition tree builder. Never executes actions."""

    def build(self, briefing: dict[str, Any]) -> TreeNode:
        """Build a decomposition ``TreeNode`` from ``briefing`` without executing anything."""
        data = briefing if isinstance(briefing, dict) else {}
        user_input = str(data.get("user_input") or "").strip() or "unspecified goal"
        task_shape = str(data.get("task_shape") or "general").strip()
        specialist_hint = data.get("specialist_hint")
        hint = str(specialist_hint).strip() if isinstance(specialist_hint, str) else None

        root_assignee = "main_brain"
        if task_shape in {"short_gen", "single_tool", "translate_short"}:
            root_assignee = "gear05"
        elif task_shape in _SHAPE_TO_ASSIGNEE:
            root_assignee = _SHAPE_TO_ASSIGNEE[task_shape]

        skeleton = data.get("draft_plan_skeleton")
        raw_steps: list[str] = []
        if isinstance(skeleton, list) and skeleton:
            raw_steps = [str(s).strip() for s in skeleton if str(s).strip()]
        else:
            parts = [
                _NUMBERED_PREFIX_RE.sub("", part).strip()
                for part in _STEP_SPLIT_RE.split(user_input)
            ]
            parts = [p for p in parts if p]
            if len(parts) > 1:
                raw_steps = parts

        children = [
            TreeNode(
                subgoal=step,
                assignee=_infer_assignee(step, task_shape, hint),
                children=[],
                status="pending",
            )
            for step in raw_steps
        ]

        return TreeNode(
            subgoal=user_input,
            assignee=root_assignee,
            children=children,
            status="pending",
        )


__all__ = ["ReAcTree", "TreeNode"]
