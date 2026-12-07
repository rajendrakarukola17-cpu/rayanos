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
CELINA_ROOT = REPO_ROOT / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


# Seams that keep production fail-closed until a trusted broker is wired.
# Production fail-closed is the DEFAULT under test. Tests exercising internal
# tool logic that need the legacy in-process behavior opt in via
# @pytest.mark.legacy_in_process; security-boundary tests stay fail-closed.
_BROKER_EXECUTOR_SEAMS = (
    ("celina_pkg.automation", "_broker_owned_input_executor_available"),
    ("celina_pkg.computer_use", "_broker_owned_mission_executor_available"),
    ("celina_pkg.controlled_computer_use", "_broker_owned_controlled_executor_available"),
    ("celina_pkg.everyday_agents", "_broker_owned_everyday_executor_available"),
    ("celina_pkg.gear0_clipboard", "_broker_owned_clipboard_executor_available"),
    ("celina_pkg.gear0_media", "_broker_owned_media_executor_available"),
    ("celina_pkg.keychain_login", "_broker_owned_keychain_executor_available"),
    ("celina_pkg.os_events", "_broker_owned_os_event_executor_available"),
    ("celina_pkg.portal_input", "_broker_owned_portal_executor_available"),
    ("celina_pkg.seed_knowledge", "_broker_owned_seed_executor_available"),
    ("celina_pkg.skills", "_broker_owned_skill_executor_available"),
    ("celina_pkg.tools", "_broker_owned_system_executor_available"),
)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "legacy_in_process: run this test with broker/issuer seams patched to the "
        "legacy in-process (non-fail-closed) behavior. Default under test is "
        "fail-closed; only opt-in legacy tests are patched.",
    )


@pytest.fixture(autouse=True)
def _restore_broker_seam_state():
    """Restore broker/issuer seam functions after every test.

    Some code paths under test (e.g. the self-improve eval worker's
    simulated issuer) assign these seams directly instead of via
    monkeypatch, which leaks the patched value into later tests.
    Snapshot whatever is loaded before the test and restore it after,
    so test order cannot change the fail-closed default. Defined
    before _test_broker_semantics so its snapshot predates that
    fixture's monkeypatching and its restore runs last.
    """
    targets = [
        ("celina_pkg.approval", "_trusted_issuer_available"),
        ("celina_pkg.autonomy.mcp_loader", "_trusted_mcp_broker_available"),
        *_BROKER_EXECUTOR_SEAMS,
    ]
    saved = {}
    for module_name, attr in targets:
        module = sys.modules.get(module_name)
        if module is not None and hasattr(module, attr):
            saved[(module, attr)] = getattr(module, attr)
    yield
    for (module, attr), value in saved.items():
        setattr(module, attr, value)


@pytest.fixture(autouse=True)
def _test_broker_semantics(monkeypatch, request):
    """Keep production fail-closed broker/issuer seams unpatched by default.

    Tests marked @pytest.mark.legacy_in_process opt into the legacy
    in-process issuer/dispatch behavior for internal-logic tests.
    Security-boundary tests and all others run against real fail-closed seams.
    """
    if request.node.get_closest_marker("legacy_in_process") is None:
        return
    import importlib

    from celina_pkg import approval
    from celina_pkg.autonomy import mcp_loader

    monkeypatch.setattr(approval, "_trusted_issuer_available", lambda: True)
    monkeypatch.setattr(mcp_loader, "_trusted_mcp_broker_available", lambda: True)
    for module_name, attr in _BROKER_EXECUTOR_SEAMS:
        module = importlib.import_module(module_name)
        monkeypatch.setattr(module, attr, lambda: True)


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
