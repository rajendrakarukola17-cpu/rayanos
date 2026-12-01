import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CELINA_DIR = Path(__file__).resolve().parent.parent / "features/celina"
if str(CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(CELINA_DIR))

from celina_pkg import config, provider_router


class TestModelResolutionAndNamespacedIds(unittest.TestCase):
    def setUp(self):
        self.nvidia = next(p for p in provider_router.PROVIDERS if p.name == "nvidia")

    def test_env_wins_over_file(self):
        with patch.dict(os.environ, {self.nvidia.model_env: "  env/model-id  "}, clear=False):
            with patch.object(config, "_get_setting", return_value="file/model-id"):
                self.assertEqual(provider_router.model_for(self.nvidia), "env/model-id")

    def test_file_used_when_env_empty_or_whitespace(self):
        with patch.dict(os.environ, {self.nvidia.model_env: "   "}, clear=False):
            with patch.object(config, "_get_setting", return_value="  file/model-id  "):
                self.assertEqual(provider_router.model_for(self.nvidia), "file/model-id")

    def test_blank_values_ignored_falls_back_to_default(self):
        with patch.dict(os.environ, {self.nvidia.model_env: ""}, clear=False):
            with patch.object(config, "_get_setting", return_value="   "):
                self.assertEqual(provider_router.model_for(self.nvidia), self.nvidia.default_model)

    def test_extract_model_ids_preserves_namespaced_and_strips_only_gemini_models_prefix(self):
        nvidia_payload = {
            "data": [
                {"id": "moonshotai/kimi-k3.1-pro"},
                {"id": "meta/llama-3.3-70b-instruct"},
                {"id": "models/not-gemini"},
            ]
        }
        self.assertEqual(
            provider_router._extract_model_ids(nvidia_payload, "nvidia"),
            ["moonshotai/kimi-k3.1-pro", "meta/llama-3.3-70b-instruct", "models/not-gemini"],
        )

        gemini_payload = {"data": [{"id": "models/gemini-2.5-flash"}, {"id": "other/model"}]}
        self.assertEqual(
            provider_router._extract_model_ids(gemini_payload, "gemini"),
            ["gemini-2.5-flash", "other/model"],
        )


if __name__ == "__main__":
    unittest.main()
