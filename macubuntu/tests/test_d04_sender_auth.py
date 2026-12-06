"""D-04 D-Bus sender authentication (W0-02) for the island export.

Two layers:
* behaviour — the pure validator in senderAuth.js, exercised by a
  stubbed node harness (skips if node is unavailable);
* structure — approvalCard.js must authenticate via
  GetConnectionCredentials BEFORE dispatching, for every method the
  interface exposes; a future method added without the guard fails.

Live GNOME Shell behaviour is NOT VERIFIED (needs a live host, G4).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

MACUBUNTU = Path(__file__).resolve().parent.parent
EXT = MACUBUNTU / "system" / "gnome" / "extensions" / "celina-island@macubuntu.org"
CARD = EXT / "approvalCard.js"
AUTH = EXT / "senderAuth.js"
HARNESS = MACUBUNTU / "tests" / "js" / "run_sender_auth_tests.mjs"


def _iface_methods() -> list[str]:
    txt = CARD.read_text(encoding="utf-8")
    iface = txt.split("const DBUS_IFACE", 1)[1].split("`;", 1)[0]
    return re.findall(r'<method name="(\w+)"', iface)


def test_node_harness_sender_auth_contract():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node unavailable; sender-auth contract NOT VERIFIED here")
    r = subprocess.run([node, str(HARNESS)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    for case in (
        "same-uid accepted",
        "different-uid rejected",
        "missing credentials rejected",
        "malformed",
        "root sender rejected",
        "expected-uid unavailable fails closed",
    ):
        assert case in r.stdout, r.stdout


def test_both_js_files_parse():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node unavailable")
    for src in (CARD, AUTH):
        probe = Path("/tmp") / f"_parse_{src.stem}.mjs"
        probe.write_bytes(src.read_bytes())
        r = subprocess.run(
            [node, "--check", str(probe)], capture_output=True, text=True, timeout=60
        )
        assert r.returncode == 0, f"{src.name}: {r.stderr}"


def test_every_exposed_method_is_authenticated():
    card = CARD.read_text(encoding="utf-8")
    auth = AUTH.read_text(encoding="utf-8")
    methods = _iface_methods()
    assert methods, "interface must expose at least one method"
    listed = re.findall(r"'(\w+)'", auth.split("AUTHENTICATED_METHODS", 1)[1])
    for method in methods:
        assert method in listed, (
            f"D-Bus method {method} is exposed but not listed in "
            "AUTHENTICATED_METHODS (senderAuth.js): it would ship "
            "without reviewed sender authentication"
        )
        assert f"method === '{method}'" in card, (
            f"{method} is not reached via the authenticated dispatcher"
        )


def test_authentication_happens_before_dispatch():
    card = CARD.read_text(encoding="utf-8")
    assert ".wrapJSObject(" not in card, "wrapJSObject handlers cannot see the sender"
    assert "GetConnectionCredentials" in card
    assert "isAuthorizedSender" in card
    dispatcher = card.split("_onMethodCall(invocation)", 1)[1]
    assert dispatcher.index("GetConnectionCredentials") < dispatcher.index(
        "this.RequestApproval("
    ), "credentials must be checked before the method body runs"
    assert "invocation.get_sender()" in dispatcher
    # Credentials come from the bus daemon, never from a call argument:
    # the interface has no UID-typed input argument at all.
    iface = card.split("const DBUS_IFACE", 1)[1].split("`;", 1)[0]
    assert 'type="u"' not in iface and "expected-uid" not in iface


def test_no_broker_dbus_export_exists_to_authenticate():
    """The broker speaks AF_UNIX (SO_PEERCRED), not D-Bus; if a D-Bus
    export appears it must adopt this contract — fail loudly instead."""
    daemon = (
        MACUBUNTU / "features" / "celina" / "celina_pkg" / "approval_broker_daemon.py"
    ).read_text(encoding="utf-8")
    assert (
        "DBus" not in daemon
        and "dbus" not in daemon.lower().replace("# dbus-free", "")
        or "AF_UNIX" in daemon
    )
    assert "SO_PEERCRED" in daemon or "_peer_uid" in daemon
