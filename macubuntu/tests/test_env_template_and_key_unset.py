import sys
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
CELINA_DIR = MACUBUNTU_DIR / "features/celina"
if str(CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(CELINA_DIR))


class TestEnvTemplateAndKeyUnset(unittest.TestCase):
    def test_env_template_has_no_paste_your_key_here(self):
        text = (CELINA_DIR / "config/env.template").read_text(encoding="utf-8")
        self.assertNotIn("PASTE_YOUR_KEY_HERE", text)
        self.assertIn('OPENROUTER_API_KEY=""', text)

    def test_provider_router_configured_treats_empty_and_sentinel_as_unset(self):
        from celina_pkg import config, provider_router
        orig = config.OPENROUTER_API_KEY
        try:
            p = next(x for x in provider_router.PROVIDERS if x.name == "openrouter")
            config.OPENROUTER_API_KEY = ""
            self.assertFalse(provider_router.configured(p))
            config.OPENROUTER_API_KEY = "PASTE_YOUR_KEY_HERE"
            self.assertFalse(provider_router.configured(p))
        finally:
            config.OPENROUTER_API_KEY = orig


if __name__ == "__main__":
    unittest.main()
