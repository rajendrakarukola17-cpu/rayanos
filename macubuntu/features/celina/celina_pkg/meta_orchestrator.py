"""Meta-Orchestrator — top-level cognition coordinator (Cognition Bench).

Sits above Main Brain and coordinates the cognition pipeline when
``CELINA_ESCALATION=orchestrator`` is enabled:
  1. Decomposes the briefing into a ReAcTree plan (lazy-imported so core
     never pulls experimental ``celina_pkg.planner`` at module scope).
  2. Runs ``WorldModel.predict(state, action)`` before committing the plan;
     if ``surprise > 0.7``, revises the plan before execution.
  3. Validates high-stakes proposed actions via ``SymbolicVerifier.verify()``
     (fail-closed on violation).
  4. Passes causal claims through ``CausalDebate.check()``.
  5. Runs ``TheoryOfMind.infer()`` before responding.
  6. Dispatches to a specialist via ``dispatcher`` or falls back to
     ``main_brain.reason()``, never inventing answers when models are absent.
"""

from __future__ import annotations

import logging
import inspect
import math
import re
from typing import Any

from .causal_debate import CausalDebate
from .gear05 import Response
from .narrative import NarrativeAgent
from .symbolic_verifier import SymbolicVerifier
from .tom_agent import TheoryOfMind
from .world_model import WorldModel

log = logging.getLogger(__name__)

_CAUSAL_RE = re.compile(
    r"\b(?:because|causes?|caused by|leads? to|results? in|therefore|if .+ then)\b",
    re.IGNORECASE,
)
_HIGH_STAKES_RE = re.compile(
    r"\b(?:rm\s+-rf|drop\s+table|truncate\s+table|mkfs|send_email|purchase|buy|pay|transfer|delete)\b",
    re.IGNORECASE,
)


def _dispatch_call(dispatcher: Any, briefing: dict[str, Any], main_brain: Any) -> Any | None:
    """Invoke ``dispatcher`` whether it is the ``dispatch`` module or a callable."""
    if dispatcher is None:
        return None
    fn = getattr(dispatcher, "dispatch", None) if not callable(dispatcher) else dispatcher
    if fn is None:
        return None
    raw_ram = briefing.get("available_ram_gb")
    ram = float(raw_ram) if raw_ram is not None else 8.0
    if not math.isfinite(ram) or ram < 0:
        ram = 0.0
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(briefing, main_brain, available_ram_gb=ram)
    try:
        signature.bind(briefing, main_brain, available_ram_gb=ram)
    except TypeError:
        return fn(briefing, main_brain)
    return fn(briefing, main_brain, available_ram_gb=ram)


class MetaOrchestrator:
    """Cognition-layer orchestrator coordinating planning, verification, and debate."""

    SURPRISE_REVISION_THRESHOLD: float = 0.7

    def __init__(
        self,
        *,
        world_model: WorldModel | None = None,
        verifier: SymbolicVerifier | None = None,
        planner: Any | None = None,
        causal_debate: CausalDebate | None = None,
        tom: TheoryOfMind | None = None,
        narrative: NarrativeAgent | None = None,
    ) -> None:
        self.world_model = world_model or WorldModel()
        self.verifier = verifier or SymbolicVerifier()
        self._planner = planner
        self.causal_debate = causal_debate or CausalDebate()
        self.tom = tom or TheoryOfMind()
        self.narrative = narrative or NarrativeAgent()

    def _get_planner(self) -> Any:
        if self._planner is None:
            # Lazy import: celina_pkg.planner is classified experimental by
            # tools/classify_modules.py and must not be imported at module scope
            # from non-experimental modules.
            from .planner.reactree import ReAcTree

            self._planner = ReAcTree()
        return self._planner

    def _extract_candidate_actions(self, briefing: dict[str, Any], tree: Any) -> list[str]:
        actions: list[str] = []
        explicit = briefing.get("proposed_actions")
        if isinstance(explicit, list):
            actions.extend(str(a) for a in explicit if str(a).strip())

        user_input = str(briefing.get("user_input") or "")
        if _HIGH_STAKES_RE.search(user_input):
            actions.append(user_input)

        for child in getattr(tree, "children", []) or []:
            subgoal = str(getattr(child, "subgoal", "") or "")
            if _HIGH_STAKES_RE.search(subgoal) and subgoal not in actions:
                actions.append(subgoal)
        return actions

    def orchestrate(
        self,
        briefing: dict[str, Any],
        main_brain: Any,
        dispatcher: Any,
    ) -> Response:
        """Orchestrate cognition modules above ``main_brain`` and ``dispatcher``."""
        data = dict(briefing) if isinstance(briefing, dict) else {}
        user_input = str(data.get("user_input") or "")
        constraints = [str(c) for c in (data.get("constraints") or [])]

        # 1. Build decomposition tree (pure, does not execute).
        tree = self._get_planner().build(data)

        # 2. WorldModel check BEFORE committing the plan.
        state: dict[str, Any] = {
            "task_shape": data.get("task_shape", "general"),
            "available_ram_gb": data.get("available_ram_gb", 8.0),
            "subgoals": [c.subgoal for c in getattr(tree, "children", [])] or [tree.subgoal],
        }
        plan_steps = getattr(tree, "children", None) or [tree]
        max_surprise = 0.0
        revised = False
        for node in plan_steps:
            state, surprise = self.world_model.predict(state, node.subgoal)
            surprise_val = float(surprise)
            if surprise_val > max_surprise:
                max_surprise = surprise_val
            if surprise_val > self.SURPRISE_REVISION_THRESHOLD:
                revised = True
                node.assignee = "main_brain"
                node.status = "revised"

        # 3. SymbolicVerifier check on high-stakes actions (fail-closed).
        candidate_actions = self._extract_candidate_actions(data, tree)
        for act in candidate_actions:
            if not self.verifier.verify(act, constraints):
                log.warning("meta_orchestrator: symbolic verifier rejected action %r", act[:120])
                return Response(
                    text="",
                    resolved_at="L5_blocked",
                    error="symbolic_verification_failed",
                    metadata={
                        "rejected_action": act,
                        "world_model_surprise": max_surprise,
                        "plan_revised": revised,
                        "tree": tree.to_dict() if hasattr(tree, "to_dict") else None,
                    },
                )

        # 4. CausalDebate for causal claims.
        causal_result: dict[str, Any] | None = None
        if data.get("task_shape") == "causal" or _CAUSAL_RE.search(user_input):
            causal_result = self.causal_debate.check(
                user_input,
                {
                    "available_ram_gb": data.get("available_ram_gb"),
                    "main_brain": main_brain,
                },
            )

        # 5. Theory of Mind inference before responding.
        tom_result = self.tom.infer(user_input, {"briefing": data})

        cognition_meta: dict[str, Any] = {
            "orchestrated": True,
            "world_model_surprise": max_surprise,
            "plan_revised": revised,
            "tree": tree.to_dict() if hasattr(tree, "to_dict") else None,
            "causal_debate": causal_result,
            "tom": tom_result,
            "verified_actions": len(candidate_actions),
        }

        # 6. Dispatch to specialist first (unless high-surprise revision routed to main_brain).
        if not revised and dispatcher is not None:
            try:
                disp = _dispatch_call(dispatcher, data, main_brain)
                if not getattr(disp, "can_retry_main_brain", True):
                    return Response(
                        text="",
                        resolved_at="L5_failed",
                        error="model_unavailable",
                        metadata={**cognition_meta, "reason": disp.reason},
                    )
                if disp is not None and getattr(disp, "responded", False):
                    resp = getattr(disp, "response", None)
                    if resp is not None and resp.ok():
                        text = resp.text
                        if data.get("task_shape") == "creative":
                            text = self.narrative.craft(text, briefing=data)
                        merged_meta = dict(resp.metadata or {})
                        merged_meta.update(cognition_meta)
                        return Response(
                            text=text,
                            resolved_at=resp.resolved_at or "L5_orchestrator",
                            emotion=resp.emotion,
                            metadata=merged_meta,
                        )
            except Exception as exc:
                log.warning("meta_orchestrator: dispatcher raised %s; falling back", exc)

        # 7. Fall back to Main Brain reasoning.
        if main_brain is None:
            return Response(
                text="",
                resolved_at="L5_failed",
                error="model_unavailable",
                metadata={**cognition_meta, "reason": "no_main_brain"},
            )

        try:
            brain_resp = main_brain.reason(data)
        except Exception as exc:
            log.warning("meta_orchestrator: main_brain.reason raised %s", exc)
            return Response(
                text="",
                resolved_at="L5_failed",
                error="model_unavailable",
                metadata={**cognition_meta, "reason": f"main_brain_raised:{type(exc).__name__}"},
            )

        if brain_resp is not None and brain_resp.ok():
            text = brain_resp.text
            if data.get("task_shape") == "creative":
                text = self.narrative.craft(text, briefing=data)
            merged_meta = dict(brain_resp.metadata or {})
            merged_meta.update(cognition_meta)
            return Response(
                text=text,
                resolved_at="L5_orchestrator",
                emotion=brain_resp.emotion,
                metadata=merged_meta,
            )

        reason = (
            (getattr(brain_resp, "metadata", None) or {}).get("reason")
            or getattr(brain_resp, "error", None)
            or "main_brain_unavailable"
        )
        return Response(
            text="",
            resolved_at="L5_failed",
            error="model_unavailable",
            metadata={**cognition_meta, "reason": reason},
        )


__all__ = ["MetaOrchestrator"]
