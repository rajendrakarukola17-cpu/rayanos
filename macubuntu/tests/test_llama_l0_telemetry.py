"""Tests for llama.cpp server client, deterministic L0 cache (<1ms), and per-request telemetry logger."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


class TestL0Cache(unittest.TestCase):
    def test_l0_cache_hit_under_1ms(self) -> None:
        from celina_pkg.l0_cache import L0Cache

        cache = L0Cache(max_entries=128, ttl_seconds=60.0)
        key = cache.make_key(messages=[{"role": "user", "content": "  What is 2+2?  "}], gear="fast")
        cache.store(key, {"content": "4", "model": "l0-cache"})

        t0 = time.perf_counter()
        hit = cache.lookup(key)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["content"], "4")
        self.assertLess(elapsed_ms, 1.0, f"L0 cache lookup took {elapsed_ms:.3f}ms (>= 1ms)")

    def test_l0_cache_normalization_and_eviction(self) -> None:
        from celina_pkg.l0_cache import L0Cache

        cache = L0Cache(max_entries=2, ttl_seconds=60.0)
        k1 = cache.make_key(messages=[{"role": "user", "content": "Hello   World"}], gear="fast")
        k1_norm = cache.make_key(messages=[{"role": "user", "content": "hello world"}], gear="fast")
        self.assertEqual(k1, k1_norm)

        cache.store(k1, {"content": "hi"})
        k2 = cache.make_key(messages=[{"role": "user", "content": "second"}], gear="fast")
        k3 = cache.make_key(messages=[{"role": "user", "content": "third"}], gear="fast")
        cache.store(k2, {"content": "2"})
        cache.store(k3, {"content": "3"})

        self.assertIsNone(cache.lookup(k1))
        self.assertIsNotNone(cache.lookup(k2))
        self.assertIsNotNone(cache.lookup(k3))


class TestRequestTelemetry(unittest.TestCase):
    def test_telemetry_logs_jsonl_record(self) -> None:
        from celina_pkg.request_telemetry import RequestTelemetryLogger

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "requests.jsonl"
            logger = RequestTelemetryLogger(log_path=log_path, max_memory_records=10)
            logger.log_request(
                request_id="req-123",
                backend="llama.cpp",
                model="qwen3-1.7b-q4_k_m",
                gear="fast",
                cache_hit=False,
                latency_ms=12.5,
                tokens_in=20,
                tokens_out=10,
                status="ok",
            )
            lines = log_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            rec = json.loads(lines[0])
            self.assertEqual(rec["request_id"], "req-123")
            self.assertEqual(rec["backend"], "llama.cpp")
            self.assertEqual(rec["status"], "ok")
            self.assertFalse(rec["cache_hit"])
            self.assertEqual(len(logger.recent()), 1)


class TestLlamaCppClient(unittest.TestCase):
    def test_chat_completions_payload_and_response(self) -> None:
        from celina_pkg.llm.llama_client import LlamaCppClient

        client = LlamaCppClient(base_url="http://127.0.0.1:8080")
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps(
            {
                "id": "chatcmpl-1",
                "model": "qwen3-1.7b",
                "choices": [{"message": {"role": "assistant", "content": "Hello from llama.cpp"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
            }
        ).encode("utf-8")
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_resp) as mock_open:
            result = client.chat_completions(
                messages=[{"role": "user", "content": "hi"}],
                model="qwen3-1.7b",
                temperature=0.2,
                max_tokens=64,
            )
        self.assertTrue(mock_open.called)
        self.assertEqual(result["choices"][0]["message"]["content"], "Hello from llama.cpp")


if __name__ == "__main__":
    unittest.main()
