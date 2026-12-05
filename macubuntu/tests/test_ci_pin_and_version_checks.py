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


def _run_guard(root, **files):
    """Run the real check_tool_pins_sync.main() against a synthetic repo tree."""
    import importlib

    (root / "macubuntu" / "tools").mkdir(parents=True, exist_ok=True)
    (root / "macubuntu" / "features" / "celina").mkdir(parents=True, exist_ok=True)
    (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)

    defaults = {
        "dev": (root / "macubuntu" / "requirements-dev.txt", "pytest==9.0.3\n"),
        "req_ci": (root / "macubuntu" / "tools" / "requirements-ci.txt", "pytest==9.0.3\n"),
        "ci": (root / ".github" / "workflows" / "ci.yml", "run: pip install pytest==9.0.3\n"),
        "celina_ci": (
            root / ".github" / "workflows" / "celina-ci.yml",
            "run: pip install pytest==9.0.3\n",
        ),
        "runtime": (
            root / "macubuntu" / "features" / "celina" / "requirements.txt",
            "pytest==9.0.3\n",
        ),
    }
    for key, (path, text) in defaults.items():
        path.write_text(files.get(key, text))
        files.setdefault(key, text)
    (root / "macubuntu/features/celina/requirements.lock").write_text(
        files.get("lock", files["runtime"])
    )

    import check_tool_pins_sync as guard

    importlib.reload(guard)
    guard.ROOT = root
    return guard.main()


class TestRequirementsCiIsCompared(unittest.TestCase):
    """Regression: requirements-ci.txt was never read by the guard at all.

    It is installed by ops-layer.yml and its own header asked that it not drift
    from ci.yml, but no check existed. Dependabot bumps macubuntu/tools while
    ci.yml and requirements-dev.txt are advanced by hand, so the tooling pins
    rotted apart unnoticed: pytest 9.2.0/9.0.3, pytest-cov 7.1.0/6.0.0,
    pytest-asyncio 1.5.0/1.3.0, PyYAML 6.0.4/6.0.2, httpx 0.29.0/0.28.1,
    filelock 4.3.2/3.16.1 were all live on main simultaneously.
    """

    def test_drift_against_requirements_dev_fails(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(
                Path(td),
                dev="pytest==9.0.3\npytest-cov==6.0.0\n",
                req_ci="pytest==9.2.0\npytest-cov==6.0.0\n",
            )
        self.assertEqual(code, 1, "requirements-ci drift vs requirements-dev.txt must fail")

    def test_drift_against_ci_yml_fails(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(
                Path(td),
                ci="run: pip install httpx==0.28.1\n",
                req_ci="httpx==0.29.0\n",
            )
        self.assertEqual(code, 1, "requirements-ci drift vs ci.yml must fail")

    def test_drift_against_celina_ci_fails(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(
                Path(td),
                celina_ci="run: pip install pytest==9.0.3\n",
                req_ci="pytest==9.2.0\n",
            )
        self.assertEqual(code, 1, "requirements-ci drift vs celina-ci.yml must fail")

    def test_agreement_passes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(Path(td))
        self.assertEqual(code, 0, "identical pins must pass")

    def test_detection_is_file_driven_not_a_hardcoded_list(self):
        """An arbitrary package nobody listed must still be caught.

        The guard used to carry a fixed tool list; jsonschema and requests both
        drifted through it because they were not on that list.
        """
        import tempfile

        for pkg in ("jsonschema", "numpy", "defusedxml", "somefuturepackage"):
            with tempfile.TemporaryDirectory() as td:
                code = _run_guard(
                    Path(td),
                    dev=f"{pkg}==1.0.0\n",
                    req_ci=f"{pkg}==2.0.0\n",
                )
            self.assertEqual(code, 1, f"{pkg} drift must be caught without a hardcoded list")

    def test_runtime_tier_is_not_confused_with_ci_tooling(self):
        """requirements-ci.txt is ops tooling; it is never installed beside the
        Celina runtime, so a version difference between those two tiers is not
        an error and must not be reported as one."""
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(
                Path(td),
                req_ci="requests==2.32.3\n",
                runtime="requests==2.34.2\n",
            )
        self.assertEqual(code, 0, "ci-tooling vs runtime tier difference must be tolerated")


class TestOriginalDevVsRuntimeBugStillCaught(unittest.TestCase):
    """PR #109 replaced the dev-vs-runtime check with a hardcoded list and lost
    this coverage; jsonschema drifted dev-vs-runtime twice (4.23.0/4.25.1, then
    4.25.1/4.26.0) and baseline.yml installs the two files together."""

    def test_jsonschema_dev_vs_runtime_drift_fails(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            code = _run_guard(
                Path(td),
                dev="jsonschema==4.25.1\n",
                runtime="jsonschema==4.26.0\n",
            )
        self.assertEqual(code, 1, "dev-vs-runtime drift must keep failing")

    def test_installer_lock_cannot_omit_or_pin_a_different_runtime_version(self):
        import tempfile

        for lock in ("", "pypdf==7.1.1\n"):
            with self.subTest(lock=lock), tempfile.TemporaryDirectory() as td:
                code = _run_guard(Path(td), runtime="pypdf==7.2.0\n", lock=lock)
                self.assertEqual(code, 1)
