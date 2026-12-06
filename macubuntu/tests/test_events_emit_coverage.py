"""End-to-end pipeline event contract, without model or network access."""

import asyncio
from types import SimpleNamespace

import pytest

from celina_pkg import events, router
from celina_pkg.gear05 import Response


@pytest.fixture
def harness(tmp_path, monkeypatch):
    events._mirror_queue.join()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(tmp_path / "events.jsonl"))
    monkeypatch.setattr(router.voice, "last_user_emotion", lambda: None)
    cr = router.CelinaRouter()
    monkeypatch.setattr(cr, "_tier0_dispatch", lambda *a, **kw: (None, None))
    monkeypatch.setattr(router._gear0, "cache_lookup", lambda *a: None)
    monkeypatch.setattr(
        router,
        "_agent2_gear0_decide",
        lambda text: {"intent": "coder", "task_shape": "coding", "confidence": 0.3},
    )
    yield cr
    events._mirror_queue.join()


def run_and_collect(cr, text, **kwargs):
    async def run():
        queue = events.subscribe()
        try:
            result = await asyncio.to_thread(cr.ask, text, **kwargs)
            await asyncio.sleep(0)
            collected = []
            while not queue.empty():
                collected.append(queue.get_nowait())
            return result, collected
        finally:
            events.unsubscribe(queue)

    return asyncio.run(run())


def stage(events_list, name, phase=None):
    return [
        e["payload"]
        for e in events_list
        if e["type"] == "pipeline.stage"
        and e["payload"]["stage"] == name
        and (phase is None or e["payload"].get("phase") == phase)
    ]


def test_l0_hit_emits_pipeline_start_and_l0_and_complete(harness, monkeypatch):
    monkeypatch.setattr(
        router.l0_cache,
        "check",
        lambda *_a, **_kw: SimpleNamespace(content="four", source="L0_test"),
    )
    result, got = run_and_collect(harness, "two plus two")
    assert result == ("four", "L0_test")
    assert [e["type"] for e in got] == ["pipeline.start", "pipeline.stage", "pipeline.complete"]
    assert got[0]["payload"]["input_len"] == len("two plus two")
    assert stage(got, "L0")[0]["hit"] is True
    assert stage(got, "L0")[0]["source"] == "L0_test"
    assert stage(got, "L0")[0]["latency_ms"] >= 0
    assert got[-1]["payload"]["resolved_at"] == "L0_test" and got[-1]["payload"]["latency_ms"] >= 0
    assert isinstance(got[-1]["payload"]["verified"], bool)


def test_l1_hit_emits_pipeline_start_and_l0miss_and_l1hit_and_complete(harness, monkeypatch):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        router._gear0, "cache_lookup", lambda _: SimpleNamespace(content="cached", latency_ms=0.5)
    )
    result, got = run_and_collect(harness, "unique semantic query xyz")
    assert result == ("cached", "gear0_l1_cache")
    assert [e["type"] for e in got] == [
        "pipeline.start",
        "pipeline.stage",
        "pipeline.stage",
        "pipeline.stage",
        "pipeline.complete",
    ]
    assert stage(got, "L0")[0]["hit"] is False and stage(got, "L0")[0]["source"] is None
    assert stage(got, "reflex")[0]["hit"] is False
    assert stage(got, "L1")[0]["hit"] is True and stage(got, "L1")[0]["latency_ms"] >= 0


def test_gear05_hit_emits_ordered_start_finish(harness, monkeypatch):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        harness, "_tier0_5_micro_classify", lambda *a, **kw: ("answer", None, "micro")
    )
    result, got = run_and_collect(harness, "unique worker request")
    assert result == ("answer", "micro")
    assert stage(got, "L1")[0]["hit"] is False
    assert stage(got, "L3", "start")[0]["backend"] == "micro"
    finish = stage(got, "L3", "finish")[0]
    assert finish["hit"] is True and finish["resolved_at"] == "micro" and finish["latency_ms"] >= 0
    assert any(e["type"] == "pipeline.route" and e["payload"]["confidence"] == 0.3 for e in got)
    assert got[-1]["type"] == "pipeline.complete"


def fake_escalation(harness, monkeypatch, specialist):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(harness, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(harness, "_tier1_available", lambda: True)
    monkeypatch.setenv("CELINA_ESCALATION", "main_brain_preempt")
    response = Response(text="escalated answer", resolved_at="L4_mainbrain")
    brain = SimpleNamespace(is_loaded=lambda: True, reason=lambda briefing: response)
    monkeypatch.setattr(router, "_agent4_get_main_brain", lambda: brain)
    monkeypatch.setattr(router, "_agent4_available_ram_gb", lambda: 16.0)
    monkeypatch.setattr(
        router._agent4_dispatch,
        "dispatch",
        lambda *a, **kw: SimpleNamespace(
            responded=bool(specialist),
            can_retry_main_brain=True,
            response=response if specialist else None,
            reason="ok",
            specialist=specialist,
            loaded=[],
            actions=[],
        ),
    )


def test_escalation_emits_route_and_escalation_and_l4_finish(harness, monkeypatch):
    fake_escalation(harness, monkeypatch, None)
    result, got = run_and_collect(harness, "unique escalation request")
    assert result[0] == "escalated answer"
    assert [e["payload"]["target"] for e in got if e["type"] == "pipeline.escalation"] == [
        "specialist",
        "main_brain",
    ]
    assert any(e["type"] == "pipeline.route" for e in got)
    decision = [e["payload"] for e in got if e["type"] == "pipeline.escalation"][-1]
    assert decision["reason"] == "low_confidence" and decision["confidence"] == 0.3
    assert stage(got, "L4", "finish")[0]["specialist"] is None
    assert got[-1]["type"] == "pipeline.complete"


def test_specialist_escalation_includes_specialist_name_in_emit(harness, monkeypatch):
    fake_escalation(harness, monkeypatch, "coder")
    result, got = run_and_collect(harness, "unique specialist request")
    assert result[0] == "escalated answer"
    finish = stage(got, "L4", "finish")[0]
    assert finish["specialist"] == "coder" and finish["latency_ms"] >= 0
    assert got[-1]["type"] == "pipeline.complete"


def test_early_return_emits_completion(harness):
    result, got = run_and_collect(harness, "")
    assert result[1] == "system"
    assert [e["type"] for e in got] == ["pipeline.start", "pipeline.complete"]
    assert got[-1]["payload"]["resolved_at"] == "system"


def test_reflex_hit_reports_reflex_not_cache(harness, monkeypatch):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(harness, "_tier0_dispatch", lambda *a, **kw: ("reflex answer", "reflex"))
    result, got = run_and_collect(harness, "ordinary reflex query")
    assert result == ("reflex answer", "reflex")
    assert stage(got, "L0")[0]["hit"] is False
    assert stage(got, "reflex")[0]["hit"] is True
    assert stage(got, "L1") == []
    assert got[-1]["type"] == "pipeline.complete"


def test_smollm_start_finish_after_micro_miss(harness, monkeypatch):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(harness, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(
        harness, "_tier0_5_smollm_generate", lambda *a, **kw: ("small answer", None, "small")
    )
    result, got = run_and_collect(harness, "worker fallback request", tier=0.5)
    assert result == ("small answer", "small")
    l3 = stage(got, "L3")
    assert [(e["backend"], e["phase"]) for e in l3] == [
        ("micro", "start"),
        ("micro", "finish"),
        ("smollm", "start"),
        ("smollm", "finish"),
    ]
    assert l3[1]["hit"] is False and l3[3]["hit"] is True
    assert l3[3]["resolved_at"] == "small" and l3[3]["latency_ms"] >= 0
    assert got[-1]["type"] == "pipeline.complete"


def test_orchestrator_emits_decision_and_finish(harness, monkeypatch):
    from celina_pkg import meta_orchestrator

    monkeypatch.setenv("CELINA_ESCALATION", "orchestrator")
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)
    monkeypatch.setattr(harness, "_tier0_5_micro_classify", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(harness, "_tier1_available", lambda: True)
    monkeypatch.setattr(harness, "_maybe_preempt_main_brain", lambda *a, **kw: (None, None))
    for name in ("_tier1_local_fast", "_tier2_local_heavy", "_tier3_cloud"):
        monkeypatch.setattr(harness, name, lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(router, "_agent4_get_main_brain", lambda: object())
    response = SimpleNamespace(
        ok=lambda: True, text="orchestrated", resolved_at="L4", metadata={"specialist": "planner"}
    )
    monkeypatch.setattr(
        meta_orchestrator,
        "MetaOrchestrator",
        lambda: SimpleNamespace(orchestrate=lambda *a: response),
    )
    result, got = run_and_collect(harness, "orchestration request")
    assert result == ("orchestrated", "orchestrator")
    for number in (1, 2, 3):
        tier = stage(got, f"tier{number}")
        assert [event["phase"] for event in tier] == ["start", "finish"]
        assert tier[1]["hit"] is False and tier[1]["latency_ms"] >= 0
    decision = [e["payload"] for e in got if e["type"] == "pipeline.escalation"]
    assert decision == [{"reason": "low_confidence", "target": "orchestrator", "confidence": 0.3}]
    assert stage(got, "L4", "finish")[0]["specialist"] == "planner"
    assert got[-1]["type"] == "pipeline.complete"


def test_exception_emits_error_completion(harness, monkeypatch):
    monkeypatch.setattr(router.l0_cache, "check", lambda *_a, **_kw: None)

    def fail(*a, **kw):
        raise RuntimeError("simulated")

    monkeypatch.setattr(harness, "_tier0_dispatch", fail)

    async def run():
        queue = events.subscribe()
        try:
            with pytest.raises(RuntimeError, match="simulated"):
                await asyncio.to_thread(harness.ask, "ordinary failed request")
            await asyncio.sleep(0)
            recorded = []
            while not queue.empty():
                recorded.append(queue.get_nowait())
            assert recorded[-1]["type"] == "pipeline.complete"
            assert recorded[-1]["payload"]["resolved_at"] == "error"
        finally:
            events.unsubscribe(queue)

    asyncio.run(run())


def test_jsonl_tail_shows_escalation_path(harness, monkeypatch, tmp_path):
    import io
    from celina_pkg import tail

    fake_escalation(harness, monkeypatch, None)
    run_and_collect(harness, "a complete escalation request")
    events._mirror_queue.join()
    output = io.StringIO()
    tail.tail(tmp_path / "events.jsonl", output=output)
    lines = output.getvalue().splitlines()
    assert len(lines) >= 10
    assert "pipeline.start" in lines[0]
    assert "pipeline.complete" in lines[-1]
    assert any("pipeline.escalation" in line and "main_brain" in line for line in lines)
    print("\n".join(lines))
