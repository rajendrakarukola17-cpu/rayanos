"""A script's --help must print its header, not its code.

Several macubuntu scripts implement -h as `sed -n '2,Np' "$0"` over the header
comment block. Any edit that adds a line to the header shifts the block, and if
the range is not adjusted the help output leaks `set -uo pipefail` and `source`
lines to the user. That happened while correcting health_check.sh's exit
contract: the header grew by one line and '2,22p' started printing code.
"""

import subprocess
import unittest
from pathlib import Path

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent

# Scripts whose -h is a sed slice of their own header.
HEADER_HELP_SCRIPTS = [
    MACUBUNTU_DIR / "ops" / "bin" / "health_check.sh",
]

CODE_MARKERS = ("set -uo pipefail", "set -Eeuo pipefail", "shellcheck source=", "source \"")


class TestHelpPrintsOnlyComments(unittest.TestCase):
    def test_help_output_contains_no_shell_code(self):
        for script in HEADER_HELP_SCRIPTS:
            r = subprocess.run(
                ["bash", str(script), "--help"], capture_output=True, text=True, timeout=60
            )
            out = r.stdout
            self.assertNotIn("No such file", out + r.stderr)
            for marker in CODE_MARKERS:
                self.assertNotIn(
                    marker, out, f"{script.name} --help leaked shell code: {marker!r}"
                )

    def test_help_output_is_not_empty(self):
        for script in HEADER_HELP_SCRIPTS:
            r = subprocess.run(
                ["bash", str(script), "--help"], capture_output=True, text=True, timeout=60
            )
            self.assertGreater(len(r.stdout.strip().splitlines()), 5, f"{script.name} --help too short")


if __name__ == "__main__":
    unittest.main()
