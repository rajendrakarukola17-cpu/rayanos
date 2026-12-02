"""Issue #45: gear0_utils.gear0_execute must accept the router dispatcher's
keyword contract (dry_run, approval_cb, status_cb, consent_cb) like every
other gear0 module, instead of raising TypeError out of ask()."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0_utils  # noqa: E402


def test_gear0_execute_accepts_dispatcher_kwargs():
    res = gear0_utils.gear0_execute(
        "convert",
        "convert 5 km to miles",
        dry_run=False,
        approval_cb=lambda *_: True,
        status_cb=lambda *_: None,
        consent_cb=lambda *_: True,
    )
    assert res is not None
    assert "3.11" in res  # 5 km ~= 3.107 miles


def test_all_gear0_executors_share_signature_contract():
    import inspect

    from celina_pkg import (
        gear0_audit, gear0_calendar, gear0_clipboard, gear0_context,
        gear0_dual, gear0_focus, gear0_graph, gear0_hardware, gear0_intent,
        gear0_iot, gear0_ledger, gear0_lists, gear0_macro, gear0_media,
        gear0_network, gear0_routines, gear0_status, gear0_contacts,
    )

    executors = [
        gear0_lists.gear0_lists_execute, gear0_ledger.gear0_ledger_execute,
        gear0_routines.gear0_routines_execute, gear0_utils.gear0_execute,
        gear0_intent.gear0_intent_execute, gear0_graph.gear0_graph_execute,
        gear0_iot.gear0_iot_execute, gear0_context.gear0_context_execute,
        gear0_audit.gear0_audit_execute, gear0_media.gear0_media_execute,
        gear0_focus.gear0_focus_execute, gear0_clipboard.gear0_clipboard_execute,
        gear0_calendar.gear0_calendar_execute, gear0_network.gear0_network_execute,
        gear0_hardware.gear0_hardware_execute, gear0_macro.gear0_macro_execute,
        gear0_status.gear0_status_execute, gear0_dual.gear0_dual_execute,
        gear0_contacts.gear0_contacts_execute,
    ]
    for fn in executors:
        params = inspect.signature(fn).parameters
        assert "dry_run" in params, fn.__module__
        assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()), fn.__module__
