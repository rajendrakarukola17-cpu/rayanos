"""The GNOME extension must work on every shell-version it advertises.

`metadata.json` claims 46-51, but on 46-49 the approval card had **no animation
and no auto-dismiss**: `card.easeAsync()` and `GLib.timeout_add_seconds_once()`
are GNOME 50+ (Clutter 17 / GLib 2.86). Simulated below against GNOME-46-shaped
stubs, the ORIGINAL code throws before the timer is ever armed:

    TypeError: card.easeAsync is not a function
        at CelinaApprovalController.RequestApproval

which is why both symptoms shared one cause -- the throw happens inside
RequestApproval(), upstream of the `timeout_add_seconds_once` call, so the
auto-dismiss timer never armed on a card that had already failed to animate.

These tests run the real .js through Node with GNOME-shaped stubs. They are a
logic check, not a shell: they do NOT prove rendering, CSS, input regions,
`Main.layoutManager.addChrome` behaviour or anything else a live GNOME session
does. That remains NOT VERIFIED without a real host.

Node is required; the test skips (never silently passes) when it is absent.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_EXT_DIR = (
    _REPO_ROOT / "macubuntu" / "system" / "gnome" / "extensions" / "celina-island@macubuntu.org"
)
_CARD = _EXT_DIR / "approvalCard.js"
_METADATA = _EXT_DIR / "metadata.json"

_NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    _NODE is None, reason="node not installed — cannot run the GJS logic simulation"
)

# Shared harness prelude. `ease_async` / `once_api` decide which GNOME we fake.
_HARNESS = """
const fs = await import('node:fs');
const SRC = process.env.CARD_JS;

let timers = [];
const calls = { tween: 0, removed: 0, destroyed: 0, signals: 0 };
const GLib = {
  PRIORITY_DEFAULT: 0,
  SOURCE_REMOVE: false,
  Variant: function (sig, vals) { this.vals = vals; },
  Source: { remove: (id) => { timers = timers.filter((t) => t.id !== id); } },
  timeout_add_seconds: (p, s, cb) => { timers.push({ id: 1, s, cb }); return 1; },
  timeout_add: (p, ms, cb) => { timers.push({ id: 900 + ms, ms, cb }); return 900 + ms; },
};
if (process.env.HAS_ONCE === '1') {
  GLib.timeout_add_seconds_once = (p, s, cb) => { timers.push({ id: 2, s, cb }); return 2; };
}
class FakeActor {
  constructor(o) { Object.assign(this, { opacity: 0, translation_y: 0 }, o); }
  connect() {}
  add_child() {}
  set_position() {}
  destroy() { calls.destroyed++; }
}
if (process.env.HAS_EASEASYNC === '1') {
  FakeActor.prototype.easeAsync = function (p) {
    calls.tween++; this.opacity = p.opacity; return Promise.resolve();
  };
}
FakeActor.prototype.ease = function (p) { calls.tween++; this.opacity = p.opacity; };

const Main = {
  layoutManager: {
    primaryMonitor: { x: 0, y: 0, width: 1920, height: 1080 },
    addChrome() {},
    removeChrome() { calls.removed++; },
  },
  panel: { height: 32 },
};
const Gio = {
  // D-04 (W0-02): the card now registers via register_object with an
  // authenticating dispatcher instead of wrapJSObject. Stub that API;
  // the compat assertions below (animation, auto-dismiss) call
  // RequestApproval directly and never exercise the dispatcher.
  DBusNodeInfo: { new_for_xml: () => ({ interfaces: [{}] }) },
  Credentials: class { get_unix_user() { return 1000; } },
  DBusCallFlags: { NONE: 0 },
  DBus: { session: {
    register_object: () => 1,
    unregister_object: () => {},
    emit_signal: () => { calls.signals++; },
    call: () => {},
  } },
};
const St = { BoxLayout: FakeActor, Label: FakeActor, Button: FakeActor };
const Clutter = { AnimationMode: {} };

const patched = fs.readFileSync(SRC, 'utf8')
  .replace(/^import .*$/gm, '')
  .replace(/export class/, 'class');
const factory = new Function(
  'GLib', 'Main', 'calls', 'FakeActor', 'Gio', 'St', 'Clutter',
  patched + '\\nreturn { CelinaApprovalController };'
);
const { CelinaApprovalController } = factory(GLib, Main, calls, FakeActor, Gio, St, Clutter);

function fireAutoDismiss() {
  const armed = timers.filter((t) => t.s === 45);
  if (armed.length !== 1) return { ok: false, why: `expected 1 auto-dismiss timer, got ${armed.length}` };
  const t = armed[0];
  timers = timers.filter((x) => x !== t);
  t.cb();
  return { ok: true, why: '' };
}
"""


def _run(script: str, *, has_easeasync: bool, has_once: bool, card: pathlib.Path | None = None):
    env = {
        "HAS_EASEASYNC": "1" if has_easeasync else "0",
        "HAS_ONCE": "1" if has_once else "0",
        "CARD_JS": str(card or _CARD),
    }
    import os

    full_env = dict(os.environ)
    full_env.update(env)
    return subprocess.run(
        [_NODE, "--input-type=module", "-e", _HARNESS + script],
        capture_output=True,
        text=True,
        timeout=60,
        env=full_env,
        check=False,
    )


# ---------------------------------------------------------------------------
# GNOME 46: no easeAsync, no timeout_add_seconds_once.
# This is the configuration that was broken.
# ---------------------------------------------------------------------------
_GNOME46_CHECK = """
const c = new CelinaApprovalController();
c.RequestApproval('r1', 'T', 'S', 'A');
const fails = [];
if (calls.tween < 1) fails.push('card was never animated on GNOME 46');
const r = fireAutoDismiss();
if (!r.ok) fails.push(r.why);
await new Promise((res) => setImmediate(res));
for (const t of timers.filter((x) => x.ms)) t.cb();
if (calls.signals !== 1) fails.push(`auto-dismiss emitted ${calls.signals} signals, expected 1`);
if (calls.removed !== 1) fails.push(`removeChrome called ${calls.removed} times, expected 1`);
if (calls.destroyed !== 1) fails.push(`card destroyed ${calls.destroyed} times, expected 1`);
if (c._timeoutId !== 0) fails.push('timeout id not cleared after dismiss');
if (fails.length) { console.error(fails.join('; ')); process.exit(1); }
console.log('OK');
"""


def test_gnome_46_has_animation_and_auto_dismiss():
    """The reported defect: both behaviours must work without the 50+ APIs."""
    result = _run(_GNOME46_CHECK, has_easeasync=False, has_once=False)
    assert result.returncode == 0, (
        "on a GNOME-46-shaped environment the approval card failed:\n"
        f"{result.stderr.strip() or result.stdout.strip()}"
    )


def test_gnome_50_behaviour_is_unchanged():
    """50+ must keep using easeAsync -- the fix must not regress the new path."""
    result = _run(_GNOME46_CHECK, has_easeasync=True, has_once=True)
    assert result.returncode == 0, (
        f"GNOME-50-shaped run regressed:\n{result.stderr.strip() or result.stdout.strip()}"
    )


def test_dismiss_cancels_the_timer():
    """A manual decision must not leave a 45s timer to fire a second signal."""
    script = """
const c = new CelinaApprovalController();
c.RequestApproval('r1', 'T', 'S', 'A');
c._resolve('r1', true);
for (const t of timers.filter((x) => x.ms)) t.cb();
const left = timers.filter((t) => t.s === 45);
if (left.length !== 0) { console.error('auto-dismiss timer survived a manual resolve'); process.exit(1); }
if (calls.signals !== 1) { console.error(`signals=${calls.signals}, expected exactly 1`); process.exit(1); }
console.log('OK');
"""
    result = _run(script, has_easeasync=False, has_once=False)
    assert result.returncode == 0, result.stderr.strip() or result.stdout.strip()


# ---------------------------------------------------------------------------
# Source-level guards (no Node needed).
# ---------------------------------------------------------------------------
def test_no_unguarded_gnome50_only_calls():
    """`timeout_add_seconds_once` must not be called; `easeAsync` only guarded."""
    src = _CARD.read_text(encoding="utf-8")
    code_lines = [
        line.strip() for line in src.splitlines() if not line.strip().startswith(("*", "//", "/*"))
    ]
    for line in code_lines:
        assert "timeout_add_seconds_once(" not in line, (
            f"unguarded GNOME 50+ call: {line!r} — it does not exist on 46-49, "
            "so this code path throws before the auto-dismiss timer is armed"
        )
    # easeAsync may only be reached behind a capability check. Find call sites,
    # then require a `typeof ... easeAsync` guard shortly before each one.
    ungated = []
    for i, line in enumerate(code_lines):
        if "easeAsync(" not in line or "typeof" in line:
            continue
        window = "\n".join(code_lines[max(0, i - 8) : i])
        if "typeof" not in window or "easeAsync" not in window:
            ungated.append(line)
    assert not ungated, (
        "easeAsync called without a capability guard: "
        f"{ungated} — on GNOME 46-49 this throws before the auto-dismiss "
        "timer is armed. Gate it on `typeof actor.easeAsync === 'function'`."
    )


def test_metadata_claim_is_backed_by_the_check():
    """46 must still be advertised, and this test file is what backs it."""
    meta = json.loads(_METADATA.read_text(encoding="utf-8"))
    versions = [str(v) for v in meta["shell-version"]]
    assert "46" in versions, (
        "shell-version no longer advertises 46 — if that was intentional, the "
        "46-safety work and this test can be deleted; if not, it is a regression"
    )
