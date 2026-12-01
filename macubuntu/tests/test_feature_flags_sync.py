import shutil
import tempfile
import unittest
from pathlib import Path
import sys

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MACUBUNTU_DIR / "ops/bin"))
from check_feature_flags_sync import check_sync


class TestFeatureFlagsSync(unittest.TestCase):
    def test_repo_registry_and_common_sh_in_sync(self):
        self.assertEqual(check_sync(MACUBUNTU_DIR), [])

    def test_drift_fails_when_registry_and_common_sh_disagree(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "ops").mkdir()
            (t / "core").mkdir()
            shutil.copy2(MACUBUNTU_DIR / "ops/features.registry.json", t / "ops/features.registry.json")
            common = (MACUBUNTU_DIR / "core/common.sh").read_text(encoding="utf-8")
            common = common.replace('ENABLE_CELINA="${ENABLE_CELINA:-true}"', 'ENABLE_CELINA="${ENABLE_CELINA:-false}"')
            (t / "core/common.sh").write_text(common, encoding="utf-8")
            errs = check_sync(t)
            self.assertTrue(any("ENABLE_CELINA" in e and "drift" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
