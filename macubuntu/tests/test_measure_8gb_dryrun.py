"""--dry-run of measure_8gb_model_switch.py must have zero side effects:
no subprocess started, no port bound, no file created, exit 0."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "tests" / "acceptance" / "measure_8gb_model_switch.py"
)


def _llama_procs() -> set[str]:
    out = subprocess.run(["pgrep", "-x", "llama-server"], capture_output=True, text=True).stdout
    return set(out.split())


class TestMeasure8gbDryRun(unittest.TestCase):
    def test_dry_run_zero_side_effects(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            before = _llama_procs()
            csv_path = Path(td) / "out.csv"
            out = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--dry-run",
                    "--csv",
                    str(csv_path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                cwd=td,
            )
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("[dry-run] OK", out.stdout)
            self.assertFalse(csv_path.exists(), "dry-run must not create the CSV")
            self.assertEqual(list(Path(td).iterdir()), [], "dry-run must create zero files")
            self.assertEqual(_llama_procs(), before, "dry-run must not start llama-server")

    def test_csv_required_without_dry_run(self) -> None:
        out = subprocess.run(
            [sys.executable, str(SCRIPT)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("--csv", out.stderr)


if __name__ == "__main__":
    unittest.main()
