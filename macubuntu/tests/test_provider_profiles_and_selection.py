import sys
import unittest
from pathlib import Path

CELINA_DIR = Path(__file__).resolve().parent.parent / "features/celina"
if str(CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(CELINA_DIR))

from celina_pkg.provider_profiles import get_profile, model_supports_task


class TestProviderProfilesAndSelection(unittest.TestCase):
    def test_unknown_model_returns_none_never_assumed_capable(self):
        self.assertIsNone(get_profile("unknown/some-model"))
        for cat in ("tools", "vision", "long_context", "reasoning"):
            self.assertIsNone(model_supports_task("unknown/some-model", cat))

    def test_known_profiles_per_task_category(self):
        self.assertTrue(model_supports_task("meta/llama-3.3-70b-instruct", "tools"))
        self.assertFalse(model_supports_task("meta/llama-3.3-70b-instruct", "vision"))
        self.assertTrue(model_supports_task("meta/llama-3.3-70b-instruct", "long_context"))
        self.assertFalse(model_supports_task("meta/llama-3.3-70b-instruct", "reasoning"))

        self.assertTrue(model_supports_task("gemini-2.5-flash", "vision"))
        self.assertTrue(model_supports_task("gemini-2.5-flash", "reasoning"))
        self.assertTrue(model_supports_task("gemini-2.5-flash", "tools"))
        self.assertTrue(model_supports_task("gemini-2.5-flash", "long_context"))


if __name__ == "__main__":
    unittest.main()
