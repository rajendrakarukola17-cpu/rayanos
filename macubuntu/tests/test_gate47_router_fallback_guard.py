"""Direct router/Media fallbacks: fake actuators and no live system effects."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import gear0_media, router


@pytest.mark.parametrize("handler", ["play", "pause", "next", "previous", "volume_up", "volume_down"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_media_executor_is_non_actuating_without_broker(monkeypatch, handler, dry_run):
    calls = []
    for name in ("media_play", "media_pause", "media_next", "media_previous", "media_volume_up", "media_volume_down"):
        monkeypatch.setattr(gear0_media, name, lambda n=name: calls.append(n) or "acted")
    result = gear0_media.gear0_media_execute(handler, "fixture", dry_run=dry_run,
                                             approval_cb=lambda *_: True)
    assert not calls
    assert result.startswith("Dry-run:" if dry_run else "Denied:")
    if not dry_run:
        assert "broker" in result.lower()


@pytest.mark.parametrize("handler", ["unknown", None, [], {}])
def test_media_unknown_handler_does_not_false_claim_denial(handler):
    assert gear0_media.gear0_media_execute(handler, "fixture") is None


def make_router():
    instance = router.CelinaRouter.__new__(router.CelinaRouter)
    instance._session_tier = None
    return instance


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("dry_run", [False, True])
def test_router_media_fallback_never_invokes_actuator(monkeypatch, cached, dry_run):
    calls = []
    monkeypatch.setattr(gear0_media, "media_volume_up", lambda: calls.append("volume") or "acted")
    monkeypatch.setattr(router.tools, "handle_fast_install_intent", lambda *a, **k: None)
    monkeypatch.setattr(router.tools, "handle_fast_intent", lambda *a, **k: None)
    monkeypatch.setattr(router.everyday_agents, "dispatch_everyday_task", lambda *a, **k: None)
    monkeypatch.setattr(router.inference_adaptive, "classify_intent_fast_bypass",
                        lambda *_a, **_k: SimpleNamespace(matched=False))
    monkeypatch.setattr(router, "_gear0_classify_cached", lambda *_: ("gear0_media", "volume_up") if cached else None)
    monkeypatch.setattr(router, "_gear0_classify_store", lambda *_: None)
    # Force earlier Gear 0 classifiers to miss, leaving the real media classifier.
    for module, name in [(router.gear0_lists, "gear0_lists_classify"),
                         (router.gear0_ledger, "gear0_ledger_classify"),
                         (router.gear0_routines, "gear0_routines_classify"),
                         (router.gear0_utils, "gear0_classify"),
                         (router.gear0_intent, "gear0_intent_classify"),
                         (router.gear0_graph, "gear0_graph_classify"),
                         (router.gear0_iot, "gear0_iot_classify"),
                         (router.gear0_context, "gear0_context_classify"),
                         (router.gear0_audit, "gear0_audit_classify")]:
        monkeypatch.setattr(module, name, lambda *_: None)
    instance = make_router()
    instance.db = SimpleNamespace(match_skill_by_trigger=lambda *_: None)
    reply, source = instance._tier0_dispatch("volume up", dry_run, lambda *_: True, None, None, None)
    assert not calls
    assert reply.startswith("Dry-run:" if dry_run else "Denied:")
    assert source == "gear0_media_volume_up"
    assert instance.last_trace.dry_run is dry_run


@pytest.mark.parametrize("prompt", ["/clear", "clear memory", "/cache clear", "clear cache", "/train", "train celina", "run everyday trainer"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_mutating_shortcuts_denied_or_simulated_without_calls(monkeypatch, prompt, dry_run):
    calls = []
    def fake(*a, **k):
        calls.append((a, k))
        return SimpleNamespace(clear=fake)
    instance = make_router()
    instance.db = SimpleNamespace(clear_history=fake)
    instance.cache = SimpleNamespace(clear=fake)
    monkeypatch.setattr(router.context_compressor, "clear_compression_state", fake)
    monkeypatch.setattr(router._sensory_mod, "get_sensory_buffer", fake)
    monkeypatch.setattr(router.everyday_trainer, "run_multi_agent_training", fake)
    reply, _ = instance.ask(prompt, dry_run=dry_run, approval_cb=lambda *_: True)
    assert not calls
    assert reply.startswith("Dry-run:" if dry_run else "Denied:")
    if not dry_run:
        assert "broker" in reply.lower()
