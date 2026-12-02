import sys
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MACUBUNTU_DIR / "ops/bin"))
from check_tool_pins_sync import parse_pins


class TestCiPinAndVersionChecks(unittest.TestCase):
    def test_comment_only_old_version_ignored(self):
        text = "# historical note: ruff==0.8.4 was used before\nrun: pip install ruff==0.17.6\n"
        pins = parse_pins(text, pip_only=True)
        self.assertEqual(pins.get("ruff"), "0.17.6")

    def test_real_mismatch_detected(self):
        dev = parse_pins("ruff==0.17.6\n")
        ci = parse_pins("run: pip install ruff==0.8.4\n", pip_only=True)
        self.assertNotEqual(dev["ruff"], ci["ruff"])


if __name__ == "__main__":
    unittest.main()
