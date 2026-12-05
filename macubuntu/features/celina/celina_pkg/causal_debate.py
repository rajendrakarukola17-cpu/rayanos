"""CausalDebate counterfactual checker (Cognition Bench).

Evaluates causal claims using a proponent/opponent counterfactual check:
- On 8 GB RAM hosts (< 12 GB available): runs strictly sequentially, sleeping
  the Main Brain if resident and waking it afterwards.
- On 16 GB / 32 GB hosts (>= 12 GB available): runs proponent and opponent in
  parallel.
- Without a model/runner: returns an honest neutral fallback
  ``{"claim": claim, "confidence": 0.5, "counterfactual": None}`` — never
  invents a counterfactual.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from . import llama_server

DebaterFn = Callable[[str, dict[str, Any]], dict[str, Any]]


class CausalDebate:
    """Two-sided causal claim checker with RAM-tier-aware scheduling."""

    PARALLEL_RAM_THRESHOLD_GB: float = 12.0

    def __init__(
        self,
        *,
        proponent: DebaterFn | None = None,
        opponent: DebaterFn | None = None,
    ) -> None:
        self._proponent = proponent
        self._opponent = opponent

    def _select_mode(self, context: dict[str, Any]) -> str:
        avail = context.get("available_ram_gb")
        if avail is not None:
            try:
                return (
                    "parallel" if float(avail) >= self.PARALLEL_RAM_THRESHOLD_GB else "sequential"
                )
            except (TypeError, ValueError):
                pass
        tier = str(context.get("ram_tier") or llama_server.detect_ram_tier())
        return "sequential" if tier == "8GB" else "parallel"

    def check(self, claim: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """Check ``claim`` and return ``{claim, confidence, counterfactual}``."""
        ctx = dict(context) if isinstance(context, dict) else {}
        claim_text = str(claim or "").strip()

        if self._proponent is None or self._opponent is None:
            return {
                "claim": claim_text,
                "confidence": 0.5,
                "counterfactual": None,
            }

        mode = self._select_mode(ctx)
        main_brain = ctx.get("main_brain")
        slept = False

        try:
            if mode == "sequential":
                if main_brain is not None and hasattr(main_brain, "is_loaded"):
                    if main_brain.is_loaded():
                        slept = bool(main_brain.sleep())
                        if not slept:
                            return {
                                "claim": claim_text,
                                "confidence": 0.5,
                                "counterfactual": None,
                            }
                pro = self._proponent(claim_text, ctx) or {}
                opp = self._opponent(claim_text, ctx) or {}
            else:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f_pro = pool.submit(self._proponent, claim_text, ctx)
                    f_opp = pool.submit(self._opponent, claim_text, ctx)
                    pro = f_pro.result() or {}
                    opp = f_opp.result() or {}
        except Exception:
            return {
                "claim": claim_text,
                "confidence": 0.5,
                "counterfactual": None,
            }
        finally:
            if slept and main_brain is not None and hasattr(main_brain, "wake"):
                main_brain.wake()

        pro_score = max(0.0, min(1.0, float(pro.get("confidence", 0.5))))
        opp_score = max(0.0, min(1.0, float(opp.get("confidence", 0.5))))
        combined = round(max(0.0, min(1.0, (pro_score + (1.0 - opp_score)) / 2.0)), 4)
        counterfactual = opp.get("counterfactual")
        return {
            "claim": claim_text,
            "confidence": combined,
            "counterfactual": str(counterfactual) if counterfactual else None,
            "mode": mode,
        }


__all__ = ["CausalDebate"]
