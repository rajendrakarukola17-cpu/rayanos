"""WP6: deterministic RAM-profile selection, explicit download, licence disclosure.

Three separate promises are tested here:

1. **Deterministic** -- the same total RAM always yields the same model. Selection
   must not depend on momentary free RAM, or two runs on one machine disagree.
2. **Explicit** -- nothing is bundled, nothing is fetched at import, and a pull is
   blocked when disk/RAM/licence say it should be.
3. **Disclosed** -- the user can see the weights licence and the on-disk cost
   before running `ollama pull`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from celina_pkg import model_selector
from celina_pkg.router import _model_licence_report

REPO_ROOT = Path(__file__).resolve().parents[1]
CELINA = REPO_ROOT / "features" / "celina"


# ---------------------------------------------------------------------------
# 1. Deterministic selection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ram_gb", [6, 8, 12, 16, 24, 32, 64])
def test_selection_is_deterministic_for_a_ram_profile(ram_gb):
    """Same RAM -> same model, every time (selection is a pure function of RAM)."""
    first = model_selector.select_ollama_model(ram_gb=ram_gb)
    for _ in range(5):
        assert model_selector.select_ollama_model(ram_gb=ram_gb)["model"] == first["model"]


def test_selection_ignores_momentary_free_ram():
    """`detect_available_ram_mb` must not feed selection.

    If it did, the chosen model would change with whatever else is running --
    the same host would silently pick a different model minute to minute.
    """
    source = (CELINA / "celina_pkg" / "model_selector.py").read_text(encoding="utf-8")
    select_body = source.split("def select_ollama_model(", 1)[1].split("\ndef ", 1)[0]
    assert "detect_available_ram_mb" not in select_body


@pytest.mark.parametrize("ram_gb", [6, 8, 12, 16, 24, 32, 64])
def test_selected_model_actually_fits_its_ram_profile(ram_gb):
    """The chosen model's min_ram_gb must fit, not merely be the largest listed."""
    chosen = model_selector.select_ollama_model(ram_gb=ram_gb)
    spec = model_selector.OLLAMA_CATALOG[chosen["model"]]
    assert spec.min_ram_gb <= ram_gb, (
        f"{chosen['model']} needs {spec.min_ram_gb}GB on a {ram_gb}GB host"
    )


def test_low_ram_host_never_gets_a_model_that_does_not_fit():
    """8 GB hosts are capped away from the vision models that would OOM."""
    chosen = model_selector.select_ollama_model(ram_gb=8)["model"]
    assert chosen not in {"qwen3.5:4b", "qwen3.5:9b", "qwen3:4b"}


# ---------------------------------------------------------------------------
# 2. Explicit download
# ---------------------------------------------------------------------------


def test_plan_for_a_well_fitting_model_is_allowed():
    plan = model_selector.plan_model_download("qwen3:1.7b", ram_gb=16, free_disk_gb=50)
    assert plan.allowed
    assert plan.blocked_by == ()
    assert plan.command == "ollama pull qwen3:1.7b"


def test_plan_blocks_on_insufficient_ram():
    plan = model_selector.plan_model_download("qwen3.5:35b-a3b", ram_gb=8, free_disk_gb=500)
    assert not plan.allowed
    assert "insufficient RAM" in plan.blocked_by


def test_plan_blocks_on_insufficient_disk():
    plan = model_selector.plan_model_download("qwen3:30b-a3b", ram_gb=64, free_disk_gb=5)
    assert not plan.allowed
    assert "insufficient disk" in plan.blocked_by


def test_plan_requires_disk_headroom_over_the_model_size():
    """A model that exactly fills the disk fails mid-extraction; demand headroom."""
    spec = model_selector.OLLAMA_CATALOG["qwen3.5:9b"]
    exact = model_selector.plan_model_download("qwen3.5:9b", ram_gb=64, free_disk_gb=spec.size_gb)
    assert not exact.allowed, "a pull that exactly fills the disk must be refused"


def test_plan_blocks_a_non_permissive_licence_by_default():
    """Gemma's bespoke terms are not accepted silently."""
    plan = model_selector.plan_model_download("gemma4:26b", ram_gb=64, free_disk_gb=200)
    assert not plan.allowed
    assert "licence not accepted" in plan.blocked_by


def test_plan_allows_the_licence_once_explicitly_accepted():
    plan = model_selector.plan_model_download(
        "gemma4:26b",
        ram_gb=64,
        free_disk_gb=200,
        accepted_licenses=frozenset({"Gemma", "Apache-2.0"}),
    )
    assert plan.allowed


def test_plan_rejects_an_unknown_tag():
    with pytest.raises(KeyError, match="not in OLLAMA_CATALOG"):
        model_selector.plan_model_download("gpt-9000", ram_gb=64, free_disk_gb=100)


def test_plan_does_not_touch_the_network(monkeypatch):
    """Planning must be pure: no subprocess, no socket."""
    import socket
    import subprocess as sp

    def explode(*a, **k):
        raise AssertionError("plan_model_download must not do I/O beyond stat()")

    monkeypatch.setattr(socket, "socket", explode)
    monkeypatch.setattr(sp, "run", explode)
    plan = model_selector.plan_model_download("qwen3:1.7b", ram_gb=16, free_disk_gb=50)
    assert plan.allowed


# ---------------------------------------------------------------------------
# 3. Nothing bundled, nothing fetched at import
# ---------------------------------------------------------------------------


def test_no_model_weights_are_tracked_in_the_repository():
    """WP6: no model weights in the default build."""
    weights = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT.parent,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if weights.returncode != 0:
        pytest.skip("git not available")
    bad = [
        line
        for line in weights.stdout.splitlines()
        if line.lower().endswith((".gguf", ".safetensors", ".onnx", ".pt", ".pth"))
    ]
    assert bad == [], f"model weights tracked in the repo: {bad}"


def test_importing_the_selector_makes_no_network_call_and_no_download():
    """Import must be inert: a clean interpreter imports it and nothing is pulled."""
    probe = """
import socket
class Blocked(socket.socket):
    def __init__(self, *a, **k):
        raise AssertionError("network access at import time")
socket.socket = Blocked
import sys
sys.path.insert(0, %r)
from celina_pkg import model_selector
assert model_selector.OLLAMA_CATALOG
print("ok")
""" % str(CELINA)
    r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ok" in r.stdout


# ---------------------------------------------------------------------------
# 4. Licence disclosure on the surfaces the user actually sees
# ---------------------------------------------------------------------------


def test_every_catalog_model_declares_a_licence():
    for tag, spec in model_selector.OLLAMA_CATALOG.items():
        assert spec.license, f"{tag} has no licence"
        assert spec.license != "unknown", f"{tag} licence was never filled in"


def test_licence_is_an_spdx_identifier_or_a_named_licence():
    for tag, spec in model_selector.OLLAMA_CATALOG.items():
        assert " " not in spec.license, f"{tag}: {spec.license!r} is not an SPDX id"
        assert spec.license[0].isupper(), f"{tag}: {spec.license!r}"


def test_model_command_discloses_licence_and_disk_cost():
    """`/model` previously showed size but no licence at all.

    Asserted on the router helper, not config.format_model_catalog: config.py is
    a hash-pinned protected file and the licence block is appended by the router.
    """
    text = _model_licence_report()
    assert "Apache-2.0" in text
    assert "on disk" in text
    assert "nothing is bundled or auto-pulled" in text


def test_model_command_flags_a_licence_that_needs_acceptance():
    text = _model_licence_report()
    assert "needs explicit acceptance" in text
    assert "gemma4:26b" in text.split("needs explicit acceptance")[0].splitlines()[-1]


def test_licence_report_comes_from_the_selector_not_a_second_copy():
    """One source of truth: the router must not hardcode a licence table."""
    text = _model_licence_report()
    for tag, spec in model_selector.OLLAMA_CATALOG.items():
        assert tag in text, f"{tag} missing from the licence report"
        assert spec.license in text, f"{tag} licence missing"


def test_licence_report_degrades_to_empty_when_the_selector_breaks(monkeypatch):
    """A broken selector must not break `/model`; the block just drops."""
    import builtins

    real_import = builtins.__import__

    def fake(name, *a, **k):
        if "model_selector" in name:
            raise ImportError("simulated missing selector")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    assert _model_licence_report() == ""
