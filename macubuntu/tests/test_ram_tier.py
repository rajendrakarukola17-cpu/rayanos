"""Agent 2 / Gear 0: detect_ram_tier_safe thresholds."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import router as _router_mod

detect_ram_tier_safe = _router_mod.detect_ram_tier_safe  # noqa: E402


def test_ram_tier_thresholds():
    assert detect_ram_tier_safe(11.9) == "8GB"
    assert detect_ram_tier_safe(15.9) == "16GB"
    assert detect_ram_tier_safe(31.9) == "32GB"
    assert detect_ram_tier_safe(10.0) == "8GB"
    assert detect_ram_tier_safe(64.0) == "32GB"
