import asyncio
import hashlib
import threading

import pytest

from celina_pkg import events, model_health


def test_model_health_missing_empty_and_drift(tmp_path, monkeypatch):
    monkeypatch.setenv("CELINA_MODEL_ROOT", str(tmp_path))
    monkeypatch.setattr(model_health, "inventory", lambda: {"test": "models/test.gguf"})
    assert model_health.check_model("test").status == "missing"
    folder = tmp_path / "models"
    folder.mkdir()
    path = folder / "test.gguf"
    path.write_bytes(b"")
    assert model_health.check_model("test").status == "corrupt"
    path.write_bytes(b"hello")
    unverified = model_health.check_model("test")
    assert unverified.status == "unavailable" and unverified.sha_ok is None
    (folder / "SHA256SUMS.gear0").write_text(hashlib.sha256(b"hello").hexdigest() + "  test.gguf\n")
    local = model_health.check_model("test")
    assert local.sha_ok and local.status == "unavailable"
    path.write_bytes(b"changed")
    assert model_health.check_model("test").status == "corrupt"
    with pytest.raises(KeyError):
        model_health.check_model("unknown")


def test_signed_digest_and_benchmark_honesty(tmp_path, monkeypatch):
    monkeypatch.setenv("CELINA_MODEL_ROOT", str(tmp_path))
    monkeypatch.setattr(model_health, "inventory", lambda: {"test": "models/test.gguf"})
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "test.gguf").write_bytes(b"model")
    monkeypatch.setattr(
        model_health, "_signed_digests", lambda: {"test.gguf": hashlib.sha256(b"model").hexdigest()}
    )
    assert model_health.check_model("test").status == "ok"
    result = model_health.check_model("test", benchmark=True)
    assert result.status == "unavailable" and result.load_ok is None


def test_events_from_thread_and_unsubscribe():
    async def run():
        queue = events.subscribe()
        thread = threading.Thread(target=events.emit, args=("pipeline.stage", {"stage": "L0"}))
        thread.start()
        thread.join()
        assert await asyncio.wait_for(queue.get(), 1) == {
            "type": "pipeline.stage",
            "payload": {"stage": "L0"},
        }
        events.unsubscribe(queue)
        events.emit("ignored", {})
        await asyncio.sleep(0)
        assert queue.empty()

    asyncio.run(run())
