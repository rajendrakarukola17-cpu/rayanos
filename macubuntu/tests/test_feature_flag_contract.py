"""Feature-flag contract for the experimental Celina subsystems.

Exit criteria this file discharges:

  * every experimental subsystem is off by default;
  * with all experimental flags off, the daemon starts and passes a smoke test.

The distinction that matters here is *default-off* vs *off*. A subsystem whose
flag merely defaults to "" while the flag is consulted only inside one handler is
fine. A subsystem that is imported at module scope with no flag at all is not:
the flag cannot turn it off, because the code already ran.

These tests run subprocesses with a scrubbed environment so that a developer
who happens to have `SELFIMPROVE_ENABLED=1` exported does not get a false pass.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]  # .../macubuntu
CELINA = REPO_ROOT / "features" / "celina"
MANIFEST = REPO_ROOT / "docs" / "architecture" / "modules.manifest.json"

# Subsystems that must be off unless explicitly enabled, and the switch that
# turns each one on. Keeping this table here (rather than deriving it) is
# deliberate: the point is to have a written contract, and the test that
# follows fails if a listed switch stops defaulting to off.
EXPERIMENTAL_SWITCHES = {
    "selfimprove": "SELFIMPROVE_ENABLED",
}


def _clean_env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal environment: no inherited CELINA/SELFIMPROVE/ENABLE_* settings."""
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": str(CELINA),
        "HOME": str(home),
        "DRY_RUN": "1",  # documented opt-out of config.py's runtime-dir creation
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if extra:
        env.update(extra)
    return env


# ---------------------------------------------------------------------------
# Every experimental subsystem has exactly one documented switch, default off
# ---------------------------------------------------------------------------


def test_selfimprove_defaults_to_off():
    """`load_flags()` with an empty config and empty env must be all-off."""
    code = """
import json
from celina_pkg.selfimprove.flags import load_flags
f = load_flags(config={}, env={})
print(json.dumps({
    "enabled": f.enabled,
    "verifiers": f.verifiers,
    "eval_harness": f.eval_harness,
    "memory": f.memory,
    "loop": f.loop,
    "optimize": f.optimize,
    "patcher": f.patcher,
}))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env=_clean_env(Path("/tmp")),
    )
    assert r.returncode == 0, r.stderr
    flags = json.loads(r.stdout.strip().splitlines()[-1])
    assert flags == {
        "enabled": False,
        "verifiers": False,
        "eval_harness": False,
        "memory": False,
        "loop": False,
        "optimize": False,
        "patcher": False,
    }, f"selfimprove subflags must all default to off, got {flags}"


def test_selfimprove_master_switch_clears_subflags():
    """Turning the master off must win even if a subflag is requested."""
    code = """
import json
from celina_pkg.selfimprove.flags import SelfImproveFlags
f = SelfImproveFlags(enabled=False, verifiers=True, loop=True)
print(json.dumps({"verifiers": f.verifiers, "loop": f.loop}))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env=_clean_env(Path("/tmp")),
    )
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"verifiers": False, "loop": False}, "master switch must clear subflags"


def test_selfimprove_requires_explicit_opt_in():
    """The switch must not turn on from an ambiguous value."""
    code = """
import json
from celina_pkg.selfimprove.flags import load_flags
out = {}
for val in ("", "0", "false", "no", "off", "maybe", "2"):
    out[val] = load_flags(config={}, env={"SELFIMPROVE_ENABLED": val}).enabled
out["1"] = load_flags(config={}, env={"SELFIMPROVE_ENABLED": "1"}).enabled
out["true"] = load_flags(config={}, env={"SELFIMPROVE_ENABLED": "true"}).enabled
print(json.dumps(out))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env=_clean_env(Path("/tmp")),
    )
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    for v in ("", "0", "false", "no", "off", "maybe", "2"):
        assert got[v] is False, f"SELFIMPROVE_ENABLED={v!r} must not enable selfimprove"
    assert got["1"] is True
    assert got["true"] is True


def test_documented_switch_is_read_by_the_code():
    """Guard against a switch that is documented but never consulted.

    The env name is not a literal in the source -- it is built as
    ``f"SELFIMPROVE_{name.upper()}"`` -- so assert on the prefix that
    construction uses rather than on the assembled string.
    """
    src = (CELINA / "celina_pkg" / "selfimprove" / "flags.py").read_text(encoding="utf-8")
    assert 'f"SELFIMPROVE_{name.upper()}"' in src, (
        "the env switch construction changed; update this contract test"
    )
    for name in EXPERIMENTAL_SWITCHES.values():
        prefix, _, rest = name.partition("_")
        assert rest == "ENABLED", "the master switch must be the *_ENABLED form"
        assert prefix == "SELFIMPROVE"


def test_every_documented_switch_actually_changes_behaviour(tmp_path):
    """A switch that is read but ineffective is worse than no switch at all."""
    code = """
import json
from celina_pkg.selfimprove.flags import load_flags
off = load_flags(config={}, env={})
on  = load_flags(config={"enabled": True}, env={})
print(json.dumps({"off": off.enabled, "on": on.enabled}))
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(CELINA),
        env=_clean_env(tmp_path),
    )
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"off": False, "on": True}, f"master switch is inert: {got}"


# ---------------------------------------------------------------------------
# With everything off, the daemon starts
# ---------------------------------------------------------------------------


def test_daemon_imports_with_all_flags_off(tmp_path):
    """Smoke test: the daemon module imports cleanly with no experimental flags."""
    code = """
import sys
import celina_pkg.dbus_service as d

assert hasattr(d, "main") or hasattr(d, "run") or any(
    n for n in dir(d) if "main" in n.lower()
), "daemon exposes no entry point"

experimental = sorted(
    m for m in sys.modules
    if m.startswith((
        "celina_pkg.selfimprove", "celina_pkg.autonomy", "celina_pkg.neural",
        "celina_pkg.proactive", "celina_pkg.planner", "celina_pkg.learning",
        "celina_pkg.plugins", "celina_pkg.artemis_bridge",
    ))
)
print("EXPERIMENTAL:" + ",".join(experimental))
print("SMOKE:OK")
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env=_clean_env(tmp_path),
    )
    assert r.returncode == 0, f"daemon failed to import with flags off:\n{r.stdout}\n{r.stderr}"
    assert "SMOKE:OK" in r.stdout
    line = next(ln for ln in r.stdout.splitlines() if ln.startswith("EXPERIMENTAL:"))
    leaked = line[len("EXPERIMENTAL:") :]
    assert leaked == "", f"experimental modules loaded with all flags off: {leaked}"


def test_router_construction_with_all_flags_off(tmp_path):
    """A router instance must be constructible with nothing enabled."""
    code = """
from celina_pkg.router import CelinaRouter
r = CelinaRouter()
assert r is not None
print("SMOKE:OK")
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env=_clean_env(tmp_path),
    )
    assert r.returncode == 0, f"router construction failed:\n{r.stdout}\n{r.stderr}"
    assert "SMOKE:OK" in r.stdout


def test_router_works_with_experimental_missing(tmp_path):
    """Removing an experimental subsystem must not break the router.

    Simulates a deployment where the experimental package was not shipped at
    all (the `plugins` subtree here): importing and constructing the router must
    still succeed, because nothing core depends on it eagerly.
    """
    code = """
import sys, builtins
_real = builtins.__import__

def _blocked(name, globals=None, locals=None, fromlist=(), level=0):
    if name.startswith("celina_pkg.plugins") or (level and fromlist and "plugins" in (fromlist or ())):
        raise ModuleNotFoundError("simulated: celina_pkg.plugins not shipped")
    return _real(name, globals, locals, fromlist, level)

builtins.__import__ = _blocked

from celina_pkg.router import CelinaRouter
r = CelinaRouter()
print("SMOKE:OK")
"""
    r = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=str(CELINA),
        env=_clean_env(tmp_path),
    )
    assert r.returncode == 0, (
        "router must survive a missing experimental subsystem:\n" + r.stdout + r.stderr
    )
    assert "SMOKE:OK" in r.stdout


# ---------------------------------------------------------------------------
# The contract is written down
# ---------------------------------------------------------------------------


def test_every_experimental_subtree_appears_in_the_manifest():
    """The flag contract is only meaningful if the subsystems are declared."""
    assert MANIFEST.is_file(), "run tools/classify_modules.py first"
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    prefixes = manifest["experimental_prefixes"]
    for expected in (
        "celina_pkg.selfimprove",
        "celina_pkg.autonomy",
        "celina_pkg.neural",
        "celina_pkg.proactive",
        "celina_pkg.planner",
        "celina_pkg.learning",
        "celina_pkg.plugins",
    ):
        assert expected in prefixes, f"{expected} is not declared experimental in the manifest"
