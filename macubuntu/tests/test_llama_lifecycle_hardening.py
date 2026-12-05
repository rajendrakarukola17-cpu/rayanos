"""Hardening tests for LlamaServer lifecycle (fake HTTP server + fake Popen)."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FakeLlamaHandler(BaseHTTPRequestHandler):
    health_status = 200
    sleep_status = 200
    wake_status = 200
    models_id = "qwen3-1.7b.gguf"
    sleep_delay_s = 0.0

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_response(self.health_status)
            self.end_headers()
            return
        if self.path == "/v1/models":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": self.models_id}]}).encode("utf-8"))
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/sleep":
            if self.sleep_delay_s > 0:
                time.sleep(self.sleep_delay_s)
            self.send_response(self.sleep_status)
            self.end_headers()
            return
        if self.path == "/wake":
            self.send_response(self.wake_status)
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()


class TestLlamaLifecycleHardening(unittest.TestCase):
    def test_sleep_404_500_returns_false(self) -> None:
        from celina_pkg.llama_server import STATE_READY, LlamaServer

        port = _free_port()

        class Handler(_FakeLlamaHandler):
            sleep_status = 404

        srv_http = HTTPServer(("127.0.0.1", port), Handler)
        t = threading.Thread(target=srv_http.serve_forever, daemon=True)
        t.start()
        try:
            ls = LlamaServer(port=port)
            ls.state = STATE_READY
            self.assertFalse(ls.sleep())
            self.assertEqual(ls.state, STATE_READY)

            Handler.sleep_status = 500
            self.assertFalse(ls.sleep())
        finally:
            srv_http.shutdown()
            srv_http.server_close()

    def test_port_already_taken_refuses_to_start(self) -> None:
        from celina_pkg.llama_server import STATE_FAILED, LlamaServer

        port = _free_port()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupier:
            occupier.bind(("127.0.0.1", port))
            occupier.listen(1)
            ls = LlamaServer(port=port)
            with self.assertRaises(RuntimeError):
                ls.load("qwen3-1.7b.gguf")
            self.assertEqual(ls.state, STATE_FAILED)
            self.assertIn("already in use", ls.last_error)

    def test_failed_popen_records_failed_state(self) -> None:
        from celina_pkg.llama_server import STATE_FAILED, LlamaServer

        server = LlamaServer(port=_free_port(), binary="missing-binary")
        with patch("subprocess.Popen", side_effect=FileNotFoundError("missing")):
            with self.assertRaises(FileNotFoundError):
                server.load("model.gguf")
        self.assertEqual(server.state, STATE_FAILED)
        self.assertIn("missing", server.last_error)
        self.assertIsNone(server._proc)

    def test_process_exits_during_start_captures_stderr(self) -> None:
        from celina_pkg.llama_server import STATE_FAILED, LlamaServer

        port = _free_port()
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 1
        mock_proc.returncode = 1
        mock_proc.stderr.read.side_effect = [b"fatal: bad gguf header", b""]

        ls = LlamaServer(port=port, ready_timeout_s=1.0)
        with patch("subprocess.Popen", return_value=mock_proc):
            with self.assertRaises(RuntimeError):
                ls.load("bad.gguf")
        self.assertEqual(ls.state, STATE_FAILED)
        self.assertIn("bad gguf header", ls.stderr_tail)

    def test_never_healthy_hits_deadline_and_cleans_up(self) -> None:
        from celina_pkg.llama_server import STATE_FAILED, LlamaServer

        port = _free_port()
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None

        ls = LlamaServer(port=port, ready_timeout_s=0.2)
        with patch("subprocess.Popen", return_value=mock_proc):
            with self.assertRaises(TimeoutError):
                ls.load("slow.gguf")
        self.assertEqual(ls.state, STATE_FAILED)
        self.assertTrue(mock_proc.terminate.called)

    def test_wrong_model_served_fails_and_unloads(self) -> None:
        from celina_pkg.llama_server import STATE_FAILED, LlamaServer

        port = _free_port()

        class Handler(_FakeLlamaHandler):
            models_id = "completely-different-model.gguf"

        srv_http = HTTPServer(("127.0.0.1", port), Handler)
        t = threading.Thread(target=srv_http.serve_forever, daemon=True)
        t.start()
        try:
            mock_proc = MagicMock()
            mock_proc.poll.return_value = None
            ls = LlamaServer(port=port, ready_timeout_s=2.0)
            with patch.object(ls, "_port_in_use", return_value=False):
                with patch("subprocess.Popen", return_value=mock_proc):
                    with self.assertRaises(RuntimeError):
                        ls.load("qwen3-1.7b.gguf")
            self.assertEqual(ls.state, STATE_FAILED)
            self.assertIn("wrong model", ls.last_error)
            self.assertTrue(mock_proc.terminate.called)
        finally:
            srv_http.shutdown()
            srv_http.server_close()


if __name__ == "__main__":
    unittest.main()
