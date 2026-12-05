"""D-04: the approval card must work on every shell-version it claims.

`metadata.json` declares `"shell-version": ["46", "47", "48", "49", "50", "51"]`
but `approvalCard.js` called three APIs that only exist in GNOME 50:

  * `Actor.easeAsync()`            -- Clutter 17
  * `GLib.timeout_add_seconds_once()` -- GLib 2.86

On 46-49 those are `undefined`, so the approval pill -- the dialog that asks
the user before a privileged action -- either never animated in or never
auto-dismissed. Neither failure is loud: `easeAsync` throws a TypeError inside
a `.catch(() => {})`, so the card stayed invisible, and a missing one-shot
timer meant an abandoned card stayed on screen forever.

These tests exercise the compatibility shims directly with a fake actor and a
fake GLib, on both the new and the old API surface. They do not need GNOME.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

EXT = (
    Path(__file__).resolve().parents[1]
    / "system"
    / "gnome"
    / "extensions"
    / "celina-island@macubuntu.org"
)
CARD = EXT / "approvalCard.js"
META = EXT / "metadata.json"


def _source() -> str:
    return CARD.read_text(encoding="utf-8")


class TestDeclaredShellVersionsAreHonest:
    def test_metadata_declares_the_range_the_code_supports(self):
        meta = json.loads(META.read_text(encoding="utf-8"))
        versions = [int(v) for v in meta["shell-version"]]
        assert min(versions) == 46, (
            f"if the shims only cover 50+, narrow shell-version instead of claiming {versions}"
        )

    def test_no_unguarded_gnome50_only_call_remains(self):
        """Every use of a 50-only API must sit behind a `typeof` capability test.

        The shims themselves contain the guard (`typeof actor.easeAsync ===
        'function'`); the bug was calling the method unconditionally. So the
        check is for a `typeof` test guarding each *distinct* API, not for the
        absence of the name.
        """
        src = _source()
        assert re.search(r"typeof\s+actor\.easeAsync\s*===\s*'function'", src), (
            "easeAsync must be capability-tested, not assumed"
        )
        assert re.search(r"typeof\s+GLib\.timeout_add_seconds_once\s*===\s*'function'", src), (
            "the one-shot timer must be capability-tested"
        )
        # No call site may use either API directly.
        body_after_helpers = src[src.index("export class CelinaApprovalController") :]
        assert ".easeAsync(" not in body_after_helpers, (
            "easeAsync is called directly again; use easeActor()"
        )
        assert "timeout_add_seconds_once(" not in body_after_helpers, (
            "the 50-only timer is called directly again; use timeoutAddSecondsOnce()"
        )

    def test_the_shims_are_defined(self):
        src = _source()
        assert "function easeActor(" in src
        assert "function timeoutAddSecondsOnce(" in src


def _find_node() -> str:
    """Absolute path to node, resolved once.

    An absolute path keeps the subprocess call unambiguous (S607) and means the
    test cannot pick up a different `node` from a modified PATH mid-run.
    """
    found = shutil.which("node")
    return found or ""


NODE = _find_node()

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to execute the JS shims")


# Extracted once as a plain string: the JS is long, and building it with an
# f-string requires escaping every brace in the harness -- which is exactly how
# a `{{` survived into the JavaScript and became a SyntaxError.
_HARNESS = r"""
const fs = require('fs');
const path = %(card)s;
const src = fs.readFileSync(path, 'utf8');

const WANTED = ['function easeActor', 'function timeoutAddSecondsOnce',
                'function sameUidOrUnknown', 'function callerUid'];

let body = '';
for (const start of WANTED) {
    const i = src.indexOf(start);
    if (i < 0) throw new Error('missing shim: ' + start);
    let depth = 0;
    for (let k = src.indexOf('{', i); k < src.length; k++) {
        if (src[k] === '{') depth++;
        else if (src[k] === '}') {
            depth--;
            if (depth === 0) { body += src.slice(i, k + 1) + '\n'; break; }
        }
    }
}

// Just enough GLib/Gio for the shims. Variant and VariantType are
// constructors in the real bindings, so they must be constructible here too --
// a plain object made `new GLib.Variant(...)` throw inside callerUid, which
// would have made the UID gate silently allow everyone.
const GLib = {
    PRIORITY_DEFAULT: 0,
    SOURCE_REMOVE: false,
    getuid: () => 1000,
    Variant: function (type, value) { this.type = type; this.value = value; },
    VariantType: function (type) { this.type = type; },
};
globalThis.GLib = GLib;
globalThis.Gio = {
    DBus: { session: {} },
    DBusCallFlags: { NONE: 0 },
    DBusError: { ACCESS_DENIED: 'denied' },
};

eval(body);

%(script)s
"""


def _run_js(script: str) -> dict:
    """Run a snippet against the shim source and return the JSON it printed."""
    harness = _HARNESS % {"card": repr(str(CARD)), "script": script}
    # NODE is an absolute path resolved above; the script is a literal built in
    # this file, never user input.
    proc = subprocess.run(  # noqa: S603 - fixed argv, absolute interpreter
        [NODE, "-e", harness], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


class TestEaseActor:
    def test_prefers_ease_async_when_present(self):
        out = _run_js("""
const calls = [];
const actor = { easeAsync(p) { calls.push(['async', p.duration]); return Promise.resolve(); },
                ease(p) { calls.push(['sync', p.duration]); } };
body += ';easeActor(actor, {duration: 220});';
(async () => {
  await easeActor(actor, {duration: 220});
  console.log(JSON.stringify({calls}));
})();
""")
        assert out["calls"] == [["async", 220]], "on GNOME 50 the native promise API should be used"

    def test_falls_back_to_ease_when_ease_async_is_absent(self):
        out = _run_js("""
const calls = [];
const actor = { ease(p) { calls.push(['sync', p.duration]); p.onComplete(); } };
(async () => {
  await easeActor(actor, {duration: 220});
  console.log(JSON.stringify({calls}));
})();
""")
        assert out["calls"] == [["sync", 220]], (
            "without easeAsync the actor must still animate, via ease()"
        )

    def test_the_fallback_promise_settles(self):
        """removeChrome() happens in .then(), so it must actually resolve."""
        out = _run_js("""
const actor = { ease(p) { p.onStopped(); } };
(async () => {
  let settled = false;
  await easeActor(actor, {duration: 160});
  settled = true;
  console.log(JSON.stringify({settled}));
})();
""")
        assert out["settled"] is True, (
            "an onStopped animation must still settle, or removeChrome() "
            "never runs and the card leaks into the chrome layer"
        )


class TestOneShotTimer:
    def test_prefers_the_once_api_when_present(self):
        out = _run_js("""
const used = [];
GLib.timeout_add_seconds_once = (prio, secs, cb) => { used.push(['once', secs]); return 7; };
const id = timeoutAddSecondsOnce(45, () => {});
console.log(JSON.stringify({used, id}));
""")
        assert out["used"] == [["once", 45]]
        assert out["id"] == 7

    def test_falls_back_and_fires_exactly_once(self):
        out = _run_js("""
const used = [];
GLib.timeout_add_seconds = (prio, secs, cb) => { used.push(['plain', secs]); return cb; };
let fires = 0;
const cb = timeoutAddSecondsOnce(45, () => { fires++; });
const ret = cb();
console.log(JSON.stringify({used, fires, remove: ret === GLib.SOURCE_REMOVE}));
""")
        assert out["used"] == [["plain", 45]], (
            "the portable form must still schedule a 45 second timer"
        )
        assert out["fires"] == 1
        assert out["remove"] is True, (
            "the callback must return SOURCE_REMOVE, or the timer repeats "
            "every 45s for the life of the shell"
        )


class TestCallerUidGate:
    def test_source_gates_the_method(self):
        src = _source()
        assert "sameUidOrUnknown(sender)" in src, (
            "RequestApproval is exported on the session bus at a well-known "
            "path; without a same-UID check any process on the bus can raise "
            "an approval card"
        )
        assert "ACCESS_DENIED" in src

    def test_a_matching_uid_is_allowed(self):
        out = _run_js("""
Gio.DBus.session = { call_sync: () => ({ deepUnpack: () => [1000] }) };
console.log(JSON.stringify({ok: sameUidOrUnknown('1.42')}));
""")
        assert out["ok"] is True

    def test_a_different_uid_is_refused(self):
        out = _run_js("""
Gio.DBus.session = { call_sync: () => ({ deepUnpack: () => [0] }) };
console.log(JSON.stringify({ok: sameUidOrUnknown('1.99')}));
""")
        assert out["ok"] is False, (
            "root (uid 0) asking a user session to approve an action must be refused, not rendered"
        )

    def test_no_sender_keeps_old_shells_working(self):
        out = _run_js("""
console.log(JSON.stringify({ok: sameUidOrUnknown(undefined)}));
""")
        assert out["ok"] is True, (
            "an old shell does not pass a sender; refusing every call there "
            "would break approvals on 46-49 entirely"
        )
