"""
Shared pytest fixtures for the macubuntu security, reliability & hardware test suite.

P0-11 / memory v2: redirect HOME / XDG_CONFIG_HOME / XDG_DATA_HOME to a temp
dir for the entire test session so the EvidenceLedger and config paths never
touch the real user's ~/.local/share/celina/ or ~/.config/celina/ audit state.
config.py resolves HOME at import time, and pytest loads conftest.py before test
modules, so redirecting here (at conftest import time) is early enough.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# --- Redirect HOME & XDG to a temp dir BEFORE any test module imports celina_pkg ---
_TEST_HOME = Path(tempfile.mkdtemp(prefix="macubuntu-test-home-"))
_TEST_XDG_CONFIG = _TEST_HOME / ".config"
_TEST_XDG_DATA = _TEST_HOME / ".local" / "share"
_TEST_XDG_CONFIG.mkdir(parents=True, exist_ok=True)
_TEST_XDG_DATA.mkdir(parents=True, exist_ok=True)

os.environ["HOME"] = str(_TEST_HOME)
os.environ["XDG_CONFIG_HOME"] = str(_TEST_XDG_CONFIG)
os.environ["XDG_DATA_HOME"] = str(_TEST_XDG_DATA)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _python3_meets_celina_floor() -> tuple[bool, str]:
    """Does the ``python3`` the installer would find on PATH satisfy >= 3.12?

    Stages 00 and 70 gate on the host ``python3``. Faking that check would be
    the same mistake as faking a version string: the gate exists precisely to
    stop a 3.11 host from getting a broken Celina install. So rather than
    override it, tests that drive install.sh are skipped when this host cannot
    satisfy it, with the real version in the reason.
    """
    import shutil
    import subprocess

    exe = shutil.which("python3")
    if exe is None:
        return False, "no python3 on PATH"
    proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [exe, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
        capture_output=True, text=True, check=False, timeout=30,
    )
    version = proc.stdout.strip() or "unknown"
    try:
        major, minor = (int(part) for part in version.split(".")[:2])
    except ValueError:
        return False, f"unparseable python3 version {version!r}"
    return (major, minor) >= (3, 12), f"host python3 is {version} ({exe})"


def pytest_configure(config: "pytest.Config") -> None:
    """Register this suite's markers (kept here as well as pytest.ini)."""
    from tests._test_broker import register_markers  # noqa: PLC0415

    register_markers(config)


def pytest_collection_modifyitems(config: "pytest.Config", items: list) -> None:
    """Apply host-capability skips.

    Two independent reasons, both reported explicitly rather than patched around:

    * requires_python_312 -- install.sh gates on python3 >= 3.12 and that gate is
      deliberately not steerable, so a host below the floor cannot run these.
    * requires_trusted_issuer -- these drive a real CHILD process that calls
      approval.request_bound_approval. Production has no authenticated issuer, so
      the child correctly reports "fixture approval was not issued". The
      pytest-only fake issuer cannot reach a subprocess, and the two ways to make
      it reachable -- an env var or a sitecustomize hook that mints tokens -- are
      exactly the production escape hatches this repo forbids. Skipping is the
      honest outcome; test_wiring_worker_fails_closed_without_issuer asserts that
      the child really does refuse.
    """
    _skip_installer_tests_below_python_floor(items)
    _skip_subprocess_tests_without_issuer(items)


def _skip_installer_tests_below_python_floor(items: list) -> None:
    """Skip installer tests on hosts below Celina's Python floor.

    Replaces the previous approach of overriding the interpreter via an env var.
    That override could point the gate at *any* interpreter, which is exactly the
    kind of production escape hatch this repo forbids; skipping keeps the real
    gate intact and states why.
    """
    ok, reason = _python3_meets_celina_floor()
    if ok:
        return
    skip = pytest.mark.skip(
        reason=f"requires Python >= 3.12 for install.sh; {reason}. "
        "Not overridden deliberately: the version gate is a real product check."
    )
    for item in items:
        if item.get_closest_marker("requires_python_312") is not None:
            item.add_marker(skip)


def _skip_subprocess_tests_without_issuer(items: list) -> None:
    """Skip tests whose child process needs an issuer production does not have.

    No detection heuristic: the marker is the declaration, because whether a
    test spawns an eval worker is not observable from the test module alone.
    """
    from celina_pkg import approval  # noqa: PLC0415

    has_issuer = approval.trusted_issuer_available() if hasattr(
        approval, "trusted_issuer_available"
    ) else False
    if has_issuer:
        return
    skip = pytest.mark.skip(
        reason="requires_trusted_issuer: production has no authenticated approval "
        "issuer, so the spawned eval worker correctly refuses to issue a fixture "
        "approval. A test-only issuer cannot cross the process boundary without a "
        "production escape hatch."
    )
    for item in items:
        if item.get_closest_marker("requires_trusted_issuer") is not None:
            item.add_marker(skip)
CELINA_ROOT = REPO_ROOT / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


# Import for its side effects: `trusted_broker` is an autouse fixture that
# installs the test-only trusted broker/issuer for logic tests. Tests that must
# observe the production fail-closed path opt out with
# `@pytest.mark.real_fail_closed`. See tests/_test_broker.py for the safety
# constraints (it refuses to import outside a pytest run).
from tests._test_broker import trusted_broker  # noqa: E402,F401


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture
def fake_calendar_issuer(monkeypatch, tmp_path):
    """Test-only approval for temporary ICS files; not production authority.

    Applied only to named calendar encoding tests. The fake binds the complete
    argument hash, enforces one use, and rejects paths outside the test directory.
    """
    from celina_pkg import approval

    issued = {}

    def request(tool, args, callback, **_kwargs):
        assert tool == "create_calendar_event" and type(args) is dict
        path = Path(args["path"]).resolve()
        assert path.is_relative_to(tmp_path.resolve())
        if callback is None:
            return None, "Denied: no test approval callback."
        if callback("test fixture", "test fixture") is not True:
            return None, "Cancelled by user."
        token = object()
        issued[token] = (tool, approval.compute_arguments_hash(tool, args))
        return token, None

    def consume(token, tool, args, **_kwargs):
        expected = issued.pop(token, None)
        actual = (tool, approval.compute_arguments_hash(tool, args))
        return (
            (True, "")
            if expected == actual
            else (False, "Denied: test fixture mismatch or replay.")
        )

    monkeypatch.setattr(approval, "request_bound_approval", request)
    monkeypatch.setattr(approval, "verify_and_consume", consume)


@pytest.fixture(autouse=True, scope="session")
def _isolate_evidence_ledger_state():
    """Isolate EvidenceLedger anchor/ledger state for deterministic test runs.

    HOME/XDG are already redirected at conftest import time (above).
    This fixture restores original env on teardown and discards the temp home dir.
    """
    old_home = os.environ.get("HOME")
    old_xdg_config = os.environ.get("XDG_CONFIG_HOME")
    old_xdg_data = os.environ.get("XDG_DATA_HOME")

    yield

    if old_home is not None:
        os.environ["HOME"] = old_home
    else:
        os.environ.pop("HOME", None)
    if old_xdg_config is not None:
        os.environ["XDG_CONFIG_HOME"] = old_xdg_config
    else:
        os.environ.pop("XDG_CONFIG_HOME", None)
    if old_xdg_data is not None:
        os.environ["XDG_DATA_HOME"] = old_xdg_data
    else:
        os.environ.pop("XDG_DATA_HOME", None)

    shutil.rmtree(_TEST_HOME, ignore_errors=True)
