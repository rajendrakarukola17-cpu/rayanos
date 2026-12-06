"""NEW-08: the Main Brain RAM tier must be re-evaluated when RAM changes.

Fails on main (bde26a5): MainBrain computes `self.tier` once in __init__ and
never re-reads detect_ram_tier(), so a VM/hardware RAM change after startup
keeps the old tier (and old model) forever.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import llama_server, main_brain  # noqa: E402


class TestNew08TierRefresh(unittest.TestCase):
    def test_tier_reevaluated_when_ram_changes(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="8GB"):
            brain = main_brain.MainBrain()
            self.assertEqual(brain.tier, "8GB")
            self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["8GB"])
            # RAM changes (VM resize, hotplug): 32 GB now
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                changed = brain.refresh_tier()
                self.assertTrue(changed)
                self.assertEqual(brain.tier, "32GB")
                self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])
                self.assertEqual(brain.keep_alive, main_brain.MainBrain.KEEP_ALIVE["32GB"])

    def test_refresh_tier_no_change_returns_false(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="16GB"):
            brain = main_brain.MainBrain()
            with patch.object(llama_server, "detect_ram_tier", return_value="16GB"):
                self.assertFalse(brain.refresh_tier())
                self.assertEqual(brain.tier, "16GB")

    def test_reason_refreshes_tier(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="8GB"):
            brain = main_brain.MainBrain()
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                # Real reason(): model file is absent in this sandbox, so it
                # returns an unavailable Response -- but it must first
                # re-evaluate the tier.
                resp = brain.reason({"task_shape": "chat", "intent": "hi"})
                self.assertFalse(resp.ok())
                self.assertEqual(brain.tier, "32GB")
                self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])


if __name__ == "__main__":
    unittest.main()
