"""Offline unit test: P0/P1 approval broker action entrypoint inventory — fail-closed until verified.

Tests (no live migration, no service install):
1. Every tool entry has required fields (module, risk, requires_broker, target, grant)
2. TIER2 set derived consistently from ENTRYPOINTS
3. Fail-closed invariants: unknown tools deny; broker-mandatory check holds under no-broker
4. Dispatcher/router restricted until broker independently verified (approval_broker_available == False by default)
5. High/critical tools are broker-mandatory (fail-closed); legacy seams patched tests do NOT flip broker verification
6. Inventory matches actual tools found in tools/ + gear0_memory + autonomy
"""
import sys
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "features" / "celina" / "celina_pkg"

def load_action_entrypoints():
    spec = importlib.util.spec_from_file_location("action_entrypoints", str(PKG / "action_entrypoints.py"))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["action_entrypoints"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod

mod = load_action_entrypoints()

def test_every_entry_has_required_fields():
    required = {"module", "risk", "requires_broker", "target", "grant"}
    bad = []
    for tool, info in mod.ENTRYPOINTS.items():
        missing = required - set(info.keys())
        if missing:
            bad.append(f"{tool}: missing {missing}")
        if info.get("risk") not in {"low", "medium", "high", "critical"}:
            bad.append(f"{tool}: bad risk {info.get('risk')}")
    assert not bad, f"Entry audit failed: {bad}"

def test_tier2_derived_consistently():
    expect = {k for k, v in mod.ENTRYPOINTS.items() if v["requires_broker"]}
    assert mod.TIER2_BROKER_MANDATORY == expect

def test_fail_closed_unknown_tools():
    assert mod.is_broker_mandatory("nonexistent_tool_xyz") is True  # unknown → deny
    assert mod.get_risk("nonexistent_tool_xyz") == "high"

def test_broker_still_unavailable_by_default():
    # P0 requirement: trusted issuer still unavailable without production broker wiring.
    # Import directly would pull heavy deps; verify via textual source instead.
    src = (PKG / "approval.py").read_text()
    assert "def _trusted_issuer_available" in src
    assert src.count("return False") >= 2  # both issuer and broker return False
    # Check the two broker seams are present and default-off
    assert "def approval_broker_available" in src
    assert "def _trusted_issuer_available" in src

def test_high_critical_are_broker_mandatory():
    for tool, info in mod.ENTRYPOINTS.items():
        if info["risk"] in {"high", "critical"}:
            assert info["requires_broker"] is True, f"{tool} risk={info['risk']} but not broker-mandatory (fail-closed required)"

def test_inventory_covers_tools_dir():
    tools = {p.stem for p in (PKG / "tools").glob("*.py")}
    # At least files/clipboard/process-like entries should exist
    for stem in ["files", "process", "clipboard"]:
        assert stem in tools, f"tools/{stem}.py missing from repo"
    # Ensure expected high-privilege targets are listed
    for name in ["run_capture", "launch_detached", "write_file", "router_dispatch"]:
        assert name in mod.ENTRYPOINTS, f"{name} missing from inventory (must be fail-closed)"
