"""Agent 4: the escalation seam in router.py, and the marker gates.

Encodes the grep-level acceptance criteria as tests so a future edit that
reintroduces the fall-through comment, adds a second AGENT 4 block, or reaches
into an Agent 1/2/3 section fails here rather than in review.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import router  # noqa: E402

ROUTER_PATH = REPO_ROOT / "features" / "celina" / "celina_pkg" / "router.py"
ROUTER_SRC = ROUTER_PATH.read_text(encoding="utf-8")


# -- the marker gates --------------------------------------------------------


def test_the_fall_through_comment_is_gone():
    """Acceptance gate: `grep` for the marker must be empty."""
    assert "Agent 4 will handle escalation here" not in ROUTER_SRC


def test_exactly_one_agent4_block_exists():
    assert ROUTER_SRC.count("# === AGENT 4: ESCALATION ===") == 1


@pytest.mark.parametrize(
    "marker",
    ["# === AGENT 1: FOUNDATION ===", "# === AGENT 2: GEAR 0 ===", "# === AGENT 3: GEAR 0.5 ==="],
)
def test_prior_agent_blocks_still_exist(marker):
    assert marker in ROUTER_SRC


def test_agent3_end_marker_still_exists():
    """The Agent 4 block is inserted inside the Agent 3 section, not after it."""
    assert "# === END AGENT 3: GEAR 0.5 ===" in ROUTER_SRC


def test_agent4_block_is_inside_the_agent3_section():
    start4 = ROUTER_SRC.index("# === AGENT 4: ESCALATION ===")
    end3 = ROUTER_SRC.index("# === END AGENT 3: GEAR 0.5 ===")
    assert start4 < end3


def test_agent4_block_comes_after_the_agent3_probe():
    """Escalation follows execute_gear05, the seam Agent 3 left for it."""
    probe = ROUTER_SRC.index("def execute_gear05(")
    start4 = ROUTER_SRC.index("# === AGENT 4: ESCALATION ===")
    assert probe < start4


# -- the public surface ------------------------------------------------------


def test_router_exposes_escalate():
    assert callable(router.escalate)


def test_router_exposes_escalation_status():
    status = router.escalation_status()
    assert isinstance(status, dict)


def test_escalation_status_reports_twenty_execution_specialists():
    """20 original execution specialists + 9 Agent 5 cognition specialists = 29."""
    assert router.escalation_status()["execution_specialists"] == 29


def test_escalation_status_reports_nine_stubs():
    """All 9 cognition stubs promoted to execution by Agent 5."""
    assert router.escalation_status()["cognition_stubs"] == 0


def test_escalation_status_reports_registry_conflicts_ok():
    assert router.escalation_status()["registry_conflicts_ok"] is True


def test_escalation_status_reports_a_tier():
    assert router.escalation_status()["tier"] in {"8GB", "16GB", "32GB"}


# -- escalate() behaviour ----------------------------------------------------


def test_escalate_with_no_models_returns_the_failure_shape():
    """In this sandbox there is no GGUF, so this is the only reachable branch."""
    resp = router.escalate(
        "debug my python Traceback",
        {"intent": "coder", "task_shape": "coding", "confidence": 0.95},
    )
    assert resp.text == ""
    assert resp.error == "model_unavailable"


def test_escalate_never_invents_text():
    """The central honesty requirement of the whole escalation path."""
    resp = router.escalate("anything at all", {"task_shape": "chat"})
    assert resp.ok() is False


def test_escalate_never_raises_on_empty_route():
    resp = router.escalate("hi", {})
    assert resp is not None


def test_escalate_never_raises_when_route_is_none():
    resp = router.escalate("hi", None)
    assert resp is not None


def test_escalate_refuses_summarised_evidence():
    resp = router.escalate(
        "q",
        {"task_shape": "chat"},
        None,
        evidence=[{"text": "raw", "summary": "pre-digested"}],
    )
    assert resp.error == "invalid_briefing"
    assert resp.text == ""


def test_escalate_refuses_a_write_tool_in_prefetch():
    resp = router.escalate(
        "q", {"task_shape": "chat"}, None, tool_prefetch={"send_email": {"to": "x"}}
    )
    assert resp.error == "invalid_briefing"
    assert "write tool" in resp.metadata["reason"]


def test_escalate_accepts_a_read_only_prefetch():
    resp = router.escalate("q", {"task_shape": "chat"}, None, tool_prefetch={"calendar_read": {}})
    assert resp.error != "invalid_briefing"


def test_escalate_returns_a_specialist_answer_when_a_runner_succeeds(tmp_path, monkeypatch):
    """End-to-end through the router with the whole model path stubbed.

    RAM is pinned rather than read: this sandbox has ~3.5 GB available, which
    is correctly below the coder's 8 GB floor, so an unpinned run exercises
    the refusal branch instead of the success branch. Pinning is what makes
    this test assert the intended path on every machine.
    """
    monkeypatch.setattr(router, "_agent4_available_ram_gb", lambda: 32.0)
    root = tmp_path / "repo"
    (root / "models").mkdir(parents=True)
    with open(root / "models" / "qwen3.5-coder-7b-q4.gguf", "wb") as fh:
        fh.truncate(101 * 1024 * 1024)
    resp = router.escalate(
        "debug my python Traceback",
        {"intent": "coder", "task_shape": "coding", "confidence": 0.9},
        runner=lambda spec, brief: "the specialist answer",
        models_root=root,
    )
    assert resp.text == "the specialist answer"


def test_escalate_falls_back_to_main_brain_when_no_specialist_matches():
    """A specialist miss must still produce an honest, non-fabricated failure."""
    resp = router.escalate(
        "hello", {"intent": "chat", "task_shape": "unroutable_xyz", "confidence": 0.99}
    )
    assert resp.error == "model_unavailable"


# -- telemetry is best-effort ------------------------------------------------


def test_log_event_swallows_a_broken_telemetry_module(monkeypatch):
    """An unrecognised event must never be a reason for escalation to fail."""

    def boom(*a, **kw):
        raise RuntimeError("telemetry down")

    monkeypatch.setattr(router._agent2_telemetry, "log_event", boom)
    router._agent4_log_event("escalation", {"reason": "ok"})  # must not raise


# -- the main brain is a cached singleton -----------------------------------


def test_main_brain_is_cached(monkeypatch):
    """Rebuilding per call would forget it had been slept, breaking the RAM rule."""
    monkeypatch.setattr(router, "_AGENT4_MAIN_BRAIN", None)
    first = router._agent4_get_main_brain()
    second = router._agent4_get_main_brain()
    assert first is second


# -- available RAM probe -----------------------------------------------------


def test_available_ram_gb_is_non_negative():
    assert router._agent4_available_ram_gb() >= 0.0


def test_available_ram_gb_falls_back_to_proc_meminfo(monkeypatch):
    """psutil absent is normal on a minimal host; /proc/meminfo must cover it."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "psutil":
            raise ImportError("no psutil")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    value = router._agent4_available_ram_gb()
    assert value >= 0.0


def test_available_ram_gb_returns_zero_when_all_probes_fail(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name == "psutil":
            raise ImportError("no psutil")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr("builtins.open", lambda *a, **kw: (_ for _ in ()).throw(OSError("no")))
    assert router._agent4_available_ram_gb() == 0.0
