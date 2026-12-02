"""Agent 3 / Gear 0.5: short-task worker behaviour (cleanup, shapes, failures).

The point of these tests is the *failure* contract as much as the happy path:
Gear 0.5 must return an empty answer with a reason, never a plausible guess.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear05  # noqa: E402

# Worker models a host would have; paths need not exist because the generator
# is injected, but the *names* drive worker selection.
WORKERS = {
    "general": Path("/models/qwen3.5-0.8b-q5_k_m.gguf"),
    "tools": Path("/models/botpsy-0.8b-q4_k_m.gguf"),
    "cleanup": Path("/models/smollm2-135m-q4_k_m.gguf"),
    "reasoning": Path("/models/lfm2.5-1.2b-thinking-q4_k_m.gguf"),
}


def _route(shape: str, confidence: float = 0.95) -> dict[str, object]:
    return {"intent": "chat", "task_shape": shape, "confidence": confidence}


class TestCleanup:
    def test_gate_case_verbatim(self):
        """Acceptance gate 2."""
        assert gear05.cleanup("  hello  ,   world  ") == "hello, world"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("a ,b", "a, b"),
            ("hello   world ,  bye", "hello world, bye"),
            ("f ( x )", "f (x)"),
            ("  ", ""),
            ("", ""),
            ("a.b", "a.b"),
            ("one .  two", "one. two"),
            ("x ;y", "x; y"),
        ],
    )
    def test_normalization_rules(self, raw, expected):
        assert gear05.cleanup(raw) == expected

    def test_number_grouping_is_not_corrupted(self):
        """A thousand separator must not become '1, 000'."""
        assert gear05.cleanup("1,000") == "1,000"


class TestShapeGating:
    @pytest.mark.parametrize("shape", ["coding", "math", "writing", "research", "general"])
    def test_shapes_outside_gear05_are_refused(self, shape):
        resp = gear05.execute_short(
            "anything", _route(shape), generator=lambda *a: "x", workers=WORKERS
        )
        assert resp.error == "model_unavailable"
        assert resp.resolved_at == "L3_failed"
        assert resp.text == ""
        assert "not served by Gear 0.5" in resp.metadata["reason"]

    @pytest.mark.parametrize("shape", sorted(gear05.GEAR05_TASK_SHAPES))
    def test_owned_shapes_are_served(self, shape):
        # single_tool is the one shape whose output is validated, so it needs a
        # real tool call rather than free text.
        output = (
            json.dumps({"name": "get_system_stats", "arguments": {}})
            if shape == "single_tool"
            else "ok"
        )
        resp = gear05.execute_short(
            "do it", _route(shape), generator=lambda *a: output, workers=WORKERS
        )
        assert resp.error is None, resp.metadata
        assert resp.resolved_at == "L0.5"

    def test_low_confidence_is_refused_not_guessed(self):
        resp = gear05.execute_short(
            "do it", _route("short_gen", 0.79), generator=lambda *a: "ok", workers=WORKERS
        )
        assert resp.error == "model_unavailable"
        assert "0.79" in resp.metadata["reason"]

    def test_confidence_exactly_at_threshold_is_accepted(self):
        resp = gear05.execute_short(
            "do it", _route("short_gen", 0.80), generator=lambda *a: "ok", workers=WORKERS
        )
        assert resp.error is None

    def test_threshold_value_is_the_specified_one(self):
        assert gear05.CONFIDENCE_THRESHOLD == 0.80


class TestFailureContainment:
    def test_no_worker_on_disk(self):
        resp = gear05.execute_short("hi", _route("short_gen"), workers={})
        assert resp.error == "model_unavailable"
        assert "no worker model on disk" in resp.metadata["reason"]

    def test_worker_raises(self):
        def boom(*_a):
            raise OSError("llama-server not found")

        resp = gear05.execute_short("hi", _route("short_gen"), generator=boom, workers=WORKERS)
        assert resp.error == "model_unavailable"
        assert resp.resolved_at == "L3_failed"
        assert "llama-server not found" in resp.metadata["reason"]

    def test_worker_returns_blank(self):
        resp = gear05.execute_short(
            "hi", _route("short_gen"), generator=lambda *a: "   ", workers=WORKERS
        )
        assert resp.error == "model_unavailable"
        assert "returned nothing" in resp.metadata["reason"]

    def test_failure_never_carries_invented_text(self):
        for gen in (lambda *a: "", lambda *a: "   "):
            resp = gear05.execute_short("hi", _route("short_gen"), generator=gen, workers=WORKERS)
            assert resp.text == "", "a failed Gear 0.5 turn must not carry text"


class TestWorkerSelection:
    def test_tool_shape_prefers_botpsy(self):
        resp = gear05.execute_short(
            "list files",
            _route("single_tool"),
            generator=lambda *a: json.dumps({"name": "get_system_stats", "arguments": {}}),
            workers=WORKERS,
        )
        assert resp.metadata["worker"] == "tools"
        assert resp.metadata["model"] == "botpsy-0.8b-q4_k_m.gguf"

    def test_short_gen_prefers_general_worker(self):
        resp = gear05.execute_short(
            "say hi", _route("short_gen"), generator=lambda *a: "hi", workers=WORKERS
        )
        assert resp.metadata["worker"] == "general"

    def test_falls_back_to_reasoning_when_general_absent(self):
        only_reasoning = {"reasoning": WORKERS["reasoning"]}
        resp = gear05.execute_short(
            "extract it", _route("extract"), generator=lambda *a: "x", workers=only_reasoning
        )
        assert resp.metadata["worker"] == "reasoning"

    def test_available_workers_reads_the_filesystem(self, tmp_path, monkeypatch):
        monkeypatch.setattr(gear05, "MODELS_DIR", tmp_path)
        assert gear05.available_workers() == {}
        (tmp_path / "botpsy-0.8b-q4_k_m.gguf").write_bytes(b"x" * 128)
        assert set(gear05.available_workers()) == {"tools"}

    def test_zero_byte_model_is_not_considered_present(self, tmp_path, monkeypatch):
        monkeypatch.setattr(gear05, "MODELS_DIR", tmp_path)
        (tmp_path / "botpsy-0.8b-q4_k_m.gguf").write_bytes(b"")
        # A truncated download must not be mistaken for a usable model.
        assert gear05.available_workers() == {}


class TestPromptAndMetadata:
    def test_output_is_normalized(self):
        resp = gear05.execute_short(
            "capital of france",
            _route("short_gen"),
            generator=lambda *a: "  Paris  ,  France ",
            workers=WORKERS,
        )
        assert resp.text == "Paris, France"

    def test_metadata_records_model_and_latency(self):
        resp = gear05.execute_short(
            "hi", _route("short_gen"), generator=lambda *a: "ok", workers=WORKERS
        )
        assert resp.metadata["model"].endswith(".gguf")
        assert resp.metadata["latency_ms"] >= 0

    def test_prompt_is_shape_specific(self):
        seen = {}

        def capture(prompt, shape, _opts):
            seen[shape] = prompt
            return "ok"

        for shape in sorted(gear05.GEAR05_TASK_SHAPES):
            gear05.execute_short("payload", _route(shape), generator=capture, workers=WORKERS)
        assert "JSON" in seen["single_tool"]
        assert "Translate" in seen["translate_short"]
        assert "Extract" in seen["extract"]
        assert "briefly" in seen["short_gen"]


class TestRetryReasoning:
    def test_absent_without_model(self, monkeypatch, tmp_path):
        monkeypatch.setattr(gear05, "MODELS_DIR", tmp_path)
        resp = gear05.retry_reasoning("think harder")
        assert resp.error == "model_unavailable"
        assert "no reasoning worker" in resp.metadata["reason"]

    def test_uses_keep_alive_zero(self, tmp_path, monkeypatch):
        """The ~1 GB model must be released as soon as the answer is out."""
        monkeypatch.setattr(gear05, "MODELS_DIR", tmp_path)
        (tmp_path / "lfm2.5-1.2b-thinking-q4_k_m.gguf").write_bytes(b"x" * 64)
        captured = {}

        def fake(model_path, prompt, options):
            captured.update(options)
            return "  the answer  "

        monkeypatch.setattr(gear05, "_llama_generate", fake)
        resp = gear05.retry_reasoning("why")
        assert resp.text == "the answer"
        assert captured["keep_alive"] == 0

    def test_escalation_marker_present(self):
        """Agent 4's seam must exist as a real, greppable line."""
        assert gear05.ESCALATION_MARKER == "# Agent 4 will handle escalation here"
        source = Path(gear05.__file__).read_text(encoding="utf-8")
        assert gear05.ESCALATION_MARKER in source
