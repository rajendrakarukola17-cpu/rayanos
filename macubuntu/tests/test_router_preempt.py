"""Task B tests: CELINA_ESCALATION=main_brain_preempt (default off)."""

from __future__ import annotations

import logging

import pytest

from celina_pkg import gear05
from celina_pkg import router as R


class _FakeMainBrain:
    def __init__(self, *, loaded: bool = True, model_path: str = "/nonexistent/model.gguf") -> None:
        self._loaded = loaded
        self.model_path = model_path
        self.load_attempts = 0

    def is_loaded(self) -> bool:
        return self._loaded


def _make_router_with_tier1(monkeypatch: pytest.MonkeyPatch):
    """Build a CelinaRouter with Tier 0.5 declining and a spied Tier 1 (Ollama)."""
    r = R.CelinaRouter()
    tier1_calls: list[str] = []

    monkeypatch.setattr(r, "_tier1_available", lambda: True)
    monkeypatch.setattr(
        r, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None), raising=False
    )
    monkeypatch.setattr(
        r, "_tier0_5_smollm_generate", lambda *a, **kw: (None, None, None), raising=False
    )

    def fake_tier1_ollama(clean, *a, **kw):
        tier1_calls.append(clean)
        return ("Ollama Tier 1 real answer", None, "tier1_local_fast")

    monkeypatch.setattr(r, "_tier1_local_fast", fake_tier1_ollama, raising=False)
    return r, tier1_calls


def test_preempt_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Env unset -> Main Brain preempt never fires and Tier 1 always runs."""
    monkeypatch.delenv("CELINA_ESCALATION", raising=False)
    r, tier1_calls = _make_router_with_tier1(monkeypatch)
    escalate_calls: list[str] = []
    monkeypatch.setattr(R, "_agent4_get_main_brain", lambda: _FakeMainBrain(loaded=True))
    monkeypatch.setattr(
        R,
        "escalate",
        lambda q, *a, **kw: (
            escalate_calls.append(q)
            or gear05.Response(text="Should not run", resolved_at="L4_mainbrain")
        ),
    )

    reply, source = r.ask("explain python generators")

    assert escalate_calls == []
    assert tier1_calls == ["explain python generators"]
    assert "Ollama Tier 1 real answer" in reply
    assert source == "tier1_local_fast"


def test_preempt_skips_tier1_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """Env=main_brain_preempt, Main Brain returns answer -> Ollama Tier 1 NOT called."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain_preempt")
    r, tier1_calls = _make_router_with_tier1(monkeypatch)
    monkeypatch.setattr(R, "_agent4_get_main_brain", lambda: _FakeMainBrain(loaded=True))
    monkeypatch.setattr(
        R,
        "escalate",
        lambda *a, **kw: gear05.Response(
            text="Main Brain preempt answer", resolved_at="L4_mainbrain"
        ),
    )

    reply, source = r.ask("complex multi-step question")

    assert tier1_calls == [], "Ollama Tier 1 must NOT be called when preempt succeeds"
    assert reply == "Main Brain preempt answer"
    assert source == "main_brain_preempt"


def test_preempt_falls_through_on_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Env=main_brain_preempt, Main Brain fails -> WARN logged, Ollama Tier 1 runs and answers."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain_preempt")
    r, tier1_calls = _make_router_with_tier1(monkeypatch)
    monkeypatch.setattr(R, "_agent4_get_main_brain", lambda: _FakeMainBrain(loaded=True))
    monkeypatch.setattr(
        R,
        "escalate",
        lambda *a, **kw: gear05.Response(
            text="",
            resolved_at="L4_failed",
            error="model_unavailable",
            metadata={"reason": "oom_guard"},
        ),
    )

    with caplog.at_level(logging.WARNING, logger="celina.router"):
        reply, source = r.ask("question when main brain fails")

    assert tier1_calls == ["question when main brain fails"], (
        "Ollama Tier 1 MUST be called when Main Brain preempt fails"
    )
    assert "Ollama Tier 1 real answer" in reply
    assert source == "tier1_local_fast"
    assert any("L4_failed" in rec.message for rec in caplog.records)


def test_preempt_falls_through_on_raise(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Env=main_brain_preempt, escalate raises -> WARN logged, Tier 1 runs, no crash."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain_preempt")
    r, tier1_calls = _make_router_with_tier1(monkeypatch)
    monkeypatch.setattr(R, "_agent4_get_main_brain", lambda: _FakeMainBrain(loaded=True))

    def boom(*a, **kw):
        raise RuntimeError("llama server crashed")

    monkeypatch.setattr(R, "escalate", boom)

    with caplog.at_level(logging.WARNING, logger="celina.router"):
        reply, source = r.ask("question when escalate raises")

    assert tier1_calls == ["question when escalate raises"]
    assert "Ollama Tier 1 real answer" in reply
    assert source == "tier1_local_fast"
    assert any("escalate raised" in rec.message for rec in caplog.records)


def test_preempt_no_model_falls_through(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Env=main_brain_preempt, no GGUF on disk & not loaded -> Tier 1 runs, escalate NOT called."""
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain_preempt")
    r, tier1_calls = _make_router_with_tier1(monkeypatch)
    escalate_calls: list[str] = []

    monkeypatch.setattr(
        R,
        "_agent4_get_main_brain",
        lambda: _FakeMainBrain(loaded=False, model_path="/definitely/absent/model.gguf"),
    )

    def must_not_attempt_load(q, *a, **kw):
        escalate_calls.append(q)
        raise AssertionError("preempt must not call escalate() when no model is loaded/present")

    monkeypatch.setattr(R, "escalate", must_not_attempt_load)

    with caplog.at_level(logging.INFO, logger="celina.router"):
        reply, source = r.ask("question with no gguf on disk")

    assert escalate_calls == []
    assert tier1_calls == ["question with no gguf on disk"]
    assert "Ollama Tier 1 real answer" in reply
    assert source == "tier1_local_fast"
    assert any("no main_brain loaded" in rec.message for rec in caplog.records)
