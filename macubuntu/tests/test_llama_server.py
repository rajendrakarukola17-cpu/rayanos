"""Acceptance tests for celina_pkg.llama_server (load, chat, sleep/wake <3s)."""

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


class TestLlamaServerAcceptance(unittest.TestCase):
    def test_load_chat_sleep_wake_under_3s(self) -> None:
        from celina_pkg.llama_server import LlamaServer, detect_ram_tier

        tier = detect_ram_tier()
        self.assertIn(tier, {"8GB", "16GB", "32GB"})

        with tempfile.TemporaryDirectory() as tmpdir:
            dummy_gguf = Path(tmpdir) / "dummy-100mb.gguf"
            # Sparse 100 MB dummy GGUF file
            with dummy_gguf.open("wb") as fh:
                fh.seek(100 * 1024 * 1024 - 1)
                fh.write(b"\0")

            srv = LlamaServer(model_path=dummy_gguf, ctx=2048, port=8080)
            cmd = srv.build_command()
            self.assertIn("--sleep-idle-seconds", cmd)
            self.assertIn("60", cmd)
            self.assertIn("--models-memory-margin", cmd)
            self.assertIn("256", cmd)

            mock_proc = MagicMock()
            mock_proc.poll.return_value = None
            with patch("subprocess.Popen", return_value=mock_proc):
                srv.load(dummy_gguf)

            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
            ).encode("utf-8")
            mock_resp.__enter__ = lambda s: s
            mock_resp.__exit__ = MagicMock(return_value=False)

            with patch("urllib.request.urlopen", return_value=mock_resp):
                out = srv.chat([{"role": "user", "content": "ping"}])
                self.assertEqual(out["choices"][0]["message"]["content"], "ok")

                t0 = time.perf_counter()
                self.assertTrue(srv.sleep())
                self.assertTrue(srv.wake())
                elapsed = time.perf_counter() - t0
                self.assertLess(elapsed, 3.0, f"sleep+wake took {elapsed:.3f}s (>= 3s)")

            srv.unload()


if __name__ == "__main__":
    unittest.main()
