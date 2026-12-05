import asyncio
import io
import json
import time
import pytest

from celina_pkg import events, tail


def test_emit_appends_to_jsonl(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    events.emit("test.event", {"x": 1})
    events._mirror_queue.join()
    assert json.loads(path.read_text())["payload"] == {"x": 1}


def test_tail_reads_existing_lines(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text(
        json.dumps({"timestamp": 1, "type": "pipeline.stage", "payload": {"stage": "L0"}}) + "\n"
    )
    out = io.StringIO()
    tail.tail(path, output=out)
    assert "pipeline.stage" in out.getvalue() and '"L0"' in out.getvalue()


def test_tail_never_blocks(monkeypatch):
    async def run():
        q = events.subscribe()
        for _ in range(100):
            q.put_nowait({})
        start = time.monotonic()
        events.emit("test", {})
        assert time.monotonic() - start < 0.5
        await asyncio.sleep(0)
        assert q.qsize() == 100
        events.unsubscribe(q)

    asyncio.run(run())


def test_jsonl_rotates_at_cap(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    monkeypatch.setattr(events, "MAX_BYTES", 150)
    events._append({"timestamp": 1, "type": "one", "payload": {"x": "x" * 30}})
    events._append({"timestamp": 2, "type": "two", "payload": {"x": "x" * 30}})
    assert json.loads(path.read_text())["type"] == "two"
    assert json.loads((tmp_path / "events.jsonl.1").read_text())["type"] == "one"


def test_tail_filter(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"timestamp": 1, "type": t, "payload": {}})
            for t in ["pipeline.route", "pipeline.escalation"]
        )
        + "\n"
    )
    output = io.StringIO()
    tail.tail(path, output=output, filter_value="escalation")
    assert "pipeline.escalation" in output.getvalue()
    assert "pipeline.route" not in output.getvalue()


def test_cross_process_tail(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    path = tmp_path / "events.jsonl"
    env = os.environ.copy()
    env["CELINA_EVENTS_FILE"] = str(path)
    env["PYTHONPATH"] = str(Path(events.__file__).resolve().parents[1])
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from celina_pkg import events; events.emit('test.event', {'x': 42}); events._mirror_queue.join()",
        ],
        env=env,
        check=True,
        timeout=5,
    )
    result = subprocess.run(
        [sys.executable, "-m", "celina_pkg", "tail", "--file", str(path)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert "test.event" in result.stdout and "42" in result.stdout


def test_tail_ignores_incomplete_record(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"timestamp": 1')
    out = io.StringIO()
    tail.tail(path, output=out)
    assert out.getvalue() == ""


def test_route_mirror_does_not_persist_arbitrary_model_output(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    events._append(
        {
            "timestamp": 1,
            "type": "pipeline.route",
            "payload": {"task_shape": "secret prompt", "intent": "coder", "confidence": 0.9},
        }
    )
    assert "secret prompt" not in path.read_text()
    assert json.loads(path.read_text())["payload"]["task_shape"] == "other"


def test_route_mirror_only_persists_safe_metadata(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    events._append(
        {
            "timestamp": 1,
            "type": "pipeline.route",
            "payload": {
                "intent": "coder",
                "task_shape": "coding",
                "confidence": "private prompt contents",
                "extra": "another private detail",
            },
        }
    )
    contents = path.read_text()
    assert "private" not in contents
    assert json.loads(contents)["payload"] == {"intent": "coder", "task_shape": "coding"}


def test_route_mirror_handles_unhashable_labels(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    events._append(
        {"timestamp": 1, "type": "pipeline.route", "payload": {"intent": {}, "task_shape": []}}
    )
    assert json.loads(path.read_text())["payload"] == {"intent": "other", "task_shape": "other"}


@pytest.mark.parametrize("confidence", [True, -1, 2, float("nan"), float("inf"), 10**500])
def test_route_mirror_discards_invalid_confidence(tmp_path, monkeypatch, confidence):
    path = tmp_path / "events.jsonl"
    monkeypatch.setenv("CELINA_EVENTS_FILE", str(path))
    events._append({"timestamp": 1, "type": "pipeline.route", "payload": {"confidence": confidence}})
    assert json.loads(path.read_text())["payload"] == {}
