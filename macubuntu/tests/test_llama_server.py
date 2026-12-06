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
            # `load()` waits for the server to be ready before returning
            # (RY-02), and "ready" now means "answering AND serving the model
            # we asked for" (review item 4). Both are stubbed so the rest of
            # the flow can be exercised without a real binary. Stubbing only
            # `health` stopped being enough when readiness started checking
            # identity as well -- this test caught that.
            with (
                patch("subprocess.Popen", return_value=mock_proc),
                patch.object(type(srv), "health", return_value=True),
                patch.object(type(srv), "ready_for", return_value=True),
            ):
                srv.load(dummy_gguf)

            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
            ).encode("utf-8")
            mock_resp.__enter__ = lambda s: s
            mock_resp.__exit__ = MagicMock(return_value=False)

            # `sleep()`/`wake()` confirm against `GET /props` rather than
            # trusting their own POST (RY-07), and an unconfirmable state is
            # not success (review item 3). So the fake has to answer /props
            # too; one canned completion body is no longer enough.
            sleep_state = {"asleep": False}

            def _fake_urlopen(req, *a, **kw):
                url = getattr(req, "full_url", str(req))
                if url.endswith("/props"):
                    body = MagicMock()
                    body.status = 200
                    body.read.return_value = json.dumps(
                        {"is_sleeping": sleep_state["asleep"], "model_path": "dummy"}
                    ).encode("utf-8")
                    body.__enter__ = lambda s: s
                    body.__exit__ = MagicMock(return_value=False)
                    return body
                if url.endswith("/sleep"):
                    sleep_state["asleep"] = True
                elif url.endswith("/wake"):
                    sleep_state["asleep"] = False
                return mock_resp

            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                out = srv.chat([{"role": "user", "content": "ping"}])
                self.assertEqual(out["choices"][0]["message"]["content"], "ok")

                t0 = time.perf_counter()
                self.assertTrue(srv.sleep())
                self.assertTrue(srv.wake())
                elapsed = time.perf_counter() - t0
                self.assertLess(elapsed, 3.0, f"sleep+wake took {elapsed:.3f}s (>= 3s)")

            srv.unload()

    def test_chat_forwards_keep_alive_into_http_payload(self) -> None:
        """The value must reach /v1/chat/completions, including zero."""
        from celina_pkg.llama_server import LlamaServer

        srv = LlamaServer(model_path="worker.gguf", port=8089)
        captured: dict[str, object] = {}
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"choices": [{"message": {"content": "ok"}}]}'
        response.__enter__ = lambda s: s
        response.__exit__ = MagicMock(return_value=False)

        def _capture(req, *args, **kwargs):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return response

        with patch.object(srv, "is_asleep", return_value=False), patch(
            "urllib.request.urlopen", side_effect=_capture
        ):
            self.assertEqual(
                srv.chat([{"role": "user", "content": "ping"}], keep_alive=0)["choices"][0]["message"]["content"],
                "ok",
            )

        self.assertEqual(captured["payload"]["keep_alive"], 0)


if __name__ == "__main__":
    unittest.main()


class TestWakeReportsFailureHonestly(unittest.TestCase):
    """`wake()` used to return True on every path.

    The `/wake` request was swallowed with `except: pass`, and the fallback
    `load()` was called unguarded with its result discarded, while its Popen sent
    stderr to DEVNULL. So a missing binary or a bad GGUF disappeared and `wake()`
    still said success -- then `chat()` blamed the connection layer for a server
    that was never started. Found by the silent-failure gate (check_silent_failures).
    """

    def _server(self, **kw):
        from celina_pkg.llama_server import LlamaServer

        # port 1 is closed, so the /wake request always fails fast.
        return LlamaServer(port=1, **kw)

    def test_wake_returns_false_when_server_cannot_be_started(self) -> None:
        server = self._server(
            model_path="/nonexistent/model.gguf",
            binary="definitely-not-a-real-binary-xyz",
        )
        self.assertFalse(server.wake())

    def test_wake_returns_false_without_a_model_to_fall_back_to(self) -> None:
        self.assertFalse(self._server(model_path=None).wake())

    def test_wake_does_not_raise_when_popen_fails(self) -> None:
        """OSError from Popen must not escape a bool-returning 'make it ready' call."""
        server = self._server(
            model_path="/nonexistent/model.gguf",
            binary="definitely-not-a-real-binary-xyz",
        )
        server.wake()  # must not raise

    def test_wake_logs_the_underlying_cause(self) -> None:
        """The failure has to be diagnosable, not just a False return."""
        server = self._server(
            model_path="/nonexistent/model.gguf",
            binary="definitely-not-a-real-binary-xyz",
        )
        with self.assertLogs("celina_pkg.llama_server", level="WARNING") as captured:
            server.wake()
        joined = "\n".join(captured.output)
        self.assertIn("could not start llama-server", joined)
        self.assertIn("definitely-not-a-real-binary-xyz", joined)

    def test_failed_sleep_does_not_claim_memory_was_released(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("unavailable")):
            self.assertFalse(self._server().sleep())

    def test_start_rejects_an_existing_listener_without_launching(self) -> None:
        server = self._server()
        with (
            patch.object(server, "_port_in_use", return_value=True),
            patch("subprocess.Popen") as popen,
            self.assertRaisesRegex(RuntimeError, "already in use"),
        ):
            server.start_ready("fixture.gguf")
        popen.assert_not_called()

    def test_failed_start_reaps_its_child(self) -> None:
        server = self._server()
        proc = MagicMock()
        proc.poll.return_value = 1
        with (
            patch("socket.create_connection", side_effect=ConnectionRefusedError),
            patch("subprocess.Popen", return_value=proc),
            self.assertRaisesRegex(RuntimeError, "exited with code"),
        ):
            server.start_ready("fixture.gguf")
        self.assertIsNone(server._proc)

    def test_cold_wake_waits_until_health_reports_ready(self) -> None:
        server = self._server(model_path="fixture.gguf")
        proc = MagicMock()
        proc.poll.return_value = None
        with (
            patch("urllib.request.urlopen", side_effect=OSError("not listening")),
            patch("socket.create_connection", side_effect=ConnectionRefusedError),
            patch("subprocess.Popen", return_value=proc),
            patch.object(server, "health", side_effect=[False, True]) as health,
            patch("time.sleep"),
        ):
            try:
                self.assertTrue(server.wake())
                self.assertEqual(health.call_count, 2)
            finally:
                server.unload()

    def test_cold_wake_does_not_report_an_exited_process_as_ready(self) -> None:
        server = self._server(model_path="fixture.gguf")
        proc = MagicMock()
        proc.poll.return_value = 1
        with (
            patch("urllib.request.urlopen", side_effect=OSError("not listening")),
            patch("socket.create_connection", side_effect=ConnectionRefusedError),
            patch("subprocess.Popen", return_value=proc),
        ):
            self.assertFalse(server.wake())
        self.assertIsNone(server._proc)


class TestSleepReportsFailureHonestly(unittest.TestCase):
    def test_sleep_returns_false_when_nothing_listening(self) -> None:
        from celina_pkg.llama_server import LlamaServer

        srv = LlamaServer(port=59999)
        self.assertFalse(srv.sleep())
        self.assertFalse(srv._sleeping)

    def test_main_brain_sleep_returns_bool(self) -> None:
        from celina_pkg.main_brain import MainBrain

        brain = MainBrain()
        mock_transport = MagicMock()
        mock_transport.sleep.return_value = False
        brain._server = mock_transport
        self.assertFalse(brain.sleep())
