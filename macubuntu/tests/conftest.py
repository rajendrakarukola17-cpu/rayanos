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
TESTS_ROOT = Path(__file__).resolve().parent
CELINA_ROOT = REPO_ROOT / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))
if str(TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(TESTS_ROOT))


@pytest.fixture
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(autouse=True)
def _scoped_test_broker(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    """Install the pytest-only broker ONLY for allowlisted non-security unit tests."""
    from _test_broker import SCOPED_NON_SECURITY_TEST_MODULES, install_test_broker

    tests_root = Path(__file__).resolve().parent
    try:
        rel_path = Path(request.path).resolve().relative_to(tests_root).as_posix()
    except ValueError:
        return None
    if rel_path not in SCOPED_NON_SECURITY_TEST_MODULES:
        return None
    return install_test_broker(monkeypatch)


@pytest.fixture
def test_broker(monkeypatch: pytest.MonkeyPatch):
    """Explicit opt-in fixture for tests that need the pytest-only approval issuer."""
    from _test_broker import install_test_broker

    return install_test_broker(monkeypatch)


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
        return (True, "") if expected == actual else (False, "Denied: test fixture mismatch or replay.")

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
