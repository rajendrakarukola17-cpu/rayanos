"""Agent 3 / Gear 0.5: `single_tool` — JSON mode and tool-call validation.

A 0.8B model asked for a tool call will happily invent a tool name or a
missing argument. These tests exist so that never reaches the dispatcher.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear05  # noqa: E402

WORKERS = {"tools": Path("/models/botpsy-0.8b-q4_k_m.gguf")}
ROUTE = {"intent": "chat", "task_shape": "single_tool", "confidence": 0.9}


def _run(reply: str) -> gear05.Response:
    return gear05.execute_short("list files", ROUTE, generator=lambda *a: reply, workers=WORKERS)


class TestParseJsonMode:
    def test_plain_object(self):
        assert gear05.parse_json_mode('{"a": 1}') == {"a": 1}

    def test_fenced_json(self):
        assert gear05.parse_json_mode('```json\n{"a": 1}\n```') == {"a": 1}

    def test_fenced_without_language_tag(self):
        assert gear05.parse_json_mode('```\n{"a": 1}\n```') == {"a": 1}

    def test_surrounded_by_prose(self):
        assert gear05.parse_json_mode('Here you go: {"a": 1} hope that helps') == {"a": 1}

    def test_nested_object(self):
        payload = '{"name": "x", "arguments": {"deep": {"k": 1}}}'
        assert gear05.parse_json_mode(payload)["arguments"]["deep"] == {"k": 1}

    @pytest.mark.parametrize("raw", ["", "   ", "no json at all", "Sure! I can help."])
    def test_rejects_missing_json(self, raw):
        with pytest.raises(ValueError):
            gear05.parse_json_mode(raw)

    def test_rejects_truncated_json(self):
        """Repairing a truncated object would mean inventing its contents."""
        with pytest.raises(ValueError):
            gear05.parse_json_mode('{"name": "get_system_stats", "arguments": {')

    def test_rejects_non_object(self):
        with pytest.raises(ValueError):
            gear05.parse_json_mode("[1, 2, 3]")


class TestValidateToolCall:
    def test_known_tool_accepted(self):
        ok, reason = gear05.validate_tool_call({"name": "get_system_stats", "arguments": {}})
        assert ok, reason

    def test_tool_alias_key(self):
        ok, _ = gear05.validate_tool_call({"tool": "get_system_stats", "args": {}})
        assert ok

    def test_unknown_tool_rejected(self):
        ok, reason = gear05.validate_tool_call({"name": "make_me_a_sandwich", "arguments": {}})
        assert not ok
        assert "unknown tool" in reason

    def test_missing_name(self):
        ok, reason = gear05.validate_tool_call({"arguments": {}})
        assert not ok
        assert "no tool name" in reason

    def test_arguments_as_json_string(self):
        ok, _ = gear05.validate_tool_call({"name": "get_system_stats", "arguments": "{}"})
        assert ok

    def test_unparseable_arguments(self):
        ok, reason = gear05.validate_tool_call(
            {"name": "get_system_stats", "arguments": "{not json"}
        )
        assert not ok
        assert "not valid JSON" in reason

    def test_arguments_not_an_object(self):
        ok, reason = gear05.validate_tool_call({"name": "get_system_stats", "arguments": [1, 2]})
        assert not ok
        assert "not an object" in reason

    def test_required_arguments_enforced(self):
        """Pick a tool that declares required parameters, then omit them."""
        from celina_pkg import tools

        target = None
        for entry in tools.TOOL_SCHEMAS:
            fn = entry.get("function", {})
            params = fn.get("parameters") or {}
            if params.get("required"):
                target = (fn["name"], params["required"])
                break
        if target is None:  # pragma: no cover - current schema always has one
            pytest.skip("no tool in TOOL_SCHEMAS declares required arguments")
        name, required = target
        ok, reason = gear05.validate_tool_call({"name": name, "arguments": {}})
        assert not ok
        assert any(r in reason for r in required)

    def test_invented_argument_rejected(self):
        ok, reason = gear05.validate_tool_call(
            {"name": "get_system_stats", "arguments": {"nonsense": 1}}
        )
        assert not ok
        assert "unknown argument" in reason


class TestJsonModeIntegration:
    def test_valid_call_returns_json_text(self):
        resp = _run(json.dumps({"name": "get_system_stats", "arguments": {}}))
        assert resp.resolved_at == "L0.5"
        assert json.loads(resp.text)["name"] == "get_system_stats"
        assert resp.metadata["tool"] == "get_system_stats"

    def test_prose_reply_fails_closed(self):
        resp = _run("Sure! I can help you list files.")
        assert resp.error == "model_unavailable"
        assert resp.resolved_at == "L3_failed"
        assert resp.text == ""

    def test_unknown_tool_fails_closed(self):
        resp = _run(json.dumps({"name": "delete_everything", "arguments": {}}))
        assert resp.error == "model_unavailable"
        assert "invalid tool call" in resp.metadata["reason"]

    def test_json_mode_requested_from_the_model(self):
        """The worker must be told to constrain decoding, not asked politely."""
        captured = {}

        def capture(_prompt, _shape, options):
            captured.update(options)
            return json.dumps({"name": "get_system_stats", "arguments": {}})

        gear05.execute_short("x", ROUTE, generator=capture, workers=WORKERS)
        assert captured["json_mode"] is True
