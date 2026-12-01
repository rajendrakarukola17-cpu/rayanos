import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

CELINA_DIR = Path(__file__).resolve().parent.parent / "features/celina"
if str(CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(CELINA_DIR))

from celina_pkg.provider_transport import (
    build_payload,
    extract_stream_delta,
    is_retryable_status,
    request_with_retry,
)


class TestProviderTransport(unittest.TestCase):
    def test_retryable_status_codes(self):
        for code in (408, 425, 429, 503, 529):
            self.assertTrue(is_retryable_status(code))
        for code in (400, 401, 403, 404, 422):
            self.assertFalse(is_retryable_status(code))

    def test_request_with_retry_529_then_503_then_200(self):
        responses = iter([
            SimpleNamespace(status_code=529),
            SimpleNamespace(status_code=503),
            SimpleNamespace(status_code=200),
        ])
        sleeps = []
        resp = request_with_retry(lambda: next(responses), max_attempts=3, sleep_fn=sleeps.append)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(all(0.0 <= s <= 1.3 for s in sleeps))

    def test_request_with_retry_never_retries_400(self):
        calls = 0

        def send():
            nonlocal calls
            calls += 1
            return SimpleNamespace(status_code=400)

        resp = request_with_retry(send, max_attempts=3, sleep_fn=lambda _: None)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(calls, 1)

    def test_build_payload_attaches_reasoning_only_when_supported(self):
        p_yes = build_payload({"model": "gemini-2.5-flash"}, "gemini-2.5-flash", reasoning_effort="high")
        self.assertEqual(p_yes["reasoning"], {"effort": "high"})

        p_no = build_payload({"model": "meta/llama-3.3-70b-instruct"}, "meta/llama-3.3-70b-instruct", reasoning_effort="high")
        self.assertNotIn("reasoning", p_no)

    def test_extract_stream_delta_separates_reasoning_from_content(self):
        chunk = {"choices": [{"delta": {"content": "Hello", "reasoning_content": "thinking..."}}]}
        content, reasoning = extract_stream_delta(chunk, include_reasoning=False)
        self.assertEqual(content, "Hello")
        self.assertEqual(reasoning, "thinking...")


if __name__ == "__main__":
    unittest.main()
