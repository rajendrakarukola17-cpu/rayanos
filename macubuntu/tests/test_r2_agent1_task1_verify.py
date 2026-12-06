"""TASK 1 verification suite (Agent 1, Round 2) — kept on main as coverage.

Each test uses a REAL fake llama-server (python child process serving HTTP on
loopback) or a REAL subprocess (`/bin/sleep`) plus a local HTTPServer — no
mocks on the wire. Verified against main bde26a5: 11/12 passed there; the
NEW-08 test passed after 7119ff2 added MainBrain.refresh_tier().
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import dispatch as dispatch_mod  # noqa: E402
from celina_pkg import llama_server, main_brain  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class FakeLlamaHandler(BaseHTTPRequestHandler):
    """Configurable fake llama-server HTTP side."""

    health_status = 200
    sleep_status = 200
    wake_status = 200
    props = {"is_sleeping": True, "model_path": "qwen3-1.7b.gguf"}
    models_id = "qwen3-1.7b.gguf"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_response(self.health_status)
            self.end_headers()
            return
        if self.path == "/props":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(self.props).encode())
            return
        if self.path == "/v1/models":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": self.models_id}]}).encode())
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/sleep":
            self.send_response(self.sleep_status)
            self.end_headers()
            return
        if self.path == "/wake":
            self.send_response(self.wake_status)
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()


def _serve(handler_cls) -> tuple[HTTPServer, threading.Thread]:
    srv = HTTPServer(("127.0.0.1", _free_port()), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


# A real child process that writes 1 MB to stderr, then serves HTTP.
_CHILD_SCRIPT = """
import sys, json
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.stderr.write("X" * (1024 * 1024))
sys.stderr.flush()
MODEL = sys.argv[2]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200); self.end_headers(); return
        if self.path == "/props":
            body = json.dumps({"is_sleeping": False, "model_path": MODEL}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(body); return
        self.send_response(404); self.end_headers()
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def _child_cmd(port: int, model: str) -> list[str]:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
        fh.write(_CHILD_SCRIPT)
    return [sys.executable, fh.name, str(port), model]


class TestTask1Verify(unittest.TestCase):
    def setUp(self) -> None:
        FakeLlamaHandler.health_status = 200
        FakeLlamaHandler.sleep_status = 200
        FakeLlamaHandler.props = {"is_sleeping": True, "model_path": "qwen3-1.7b.gguf"}

    # 1. sleep/unload return verified results; unconfirmed means failure
    def test_sleep_unconfirmed_is_failure(self) -> None:
        srv, _ = _serve(FakeLlamaHandler)
        port = srv.server_address[1]
        try:
            ls = llama_server.LlamaServer(port=port)
            ls.state = llama_server.STATE_READY
            # accepted + confirmed sleeping -> True
            self.assertTrue(ls.sleep())
            # accepted but /props says NOT sleeping -> False
            FakeLlamaHandler.props = {"is_sleeping": False, "model_path": "qwen3-1.7b.gguf"}
            self.assertFalse(ls.sleep())
            # 404 -> False
            FakeLlamaHandler.sleep_status = 404
            self.assertFalse(ls.sleep())
            # 500 -> False
            FakeLlamaHandler.sleep_status = 500
            self.assertFalse(ls.sleep())
        finally:
            srv.shutdown()
            srv.server_close()
        # nothing listening -> False
        ls2 = llama_server.LlamaServer(port=_free_port())
        self.assertFalse(ls2.sleep())

    def test_unload_confirmed_process_exit(self) -> None:
        ls = llama_server.LlamaServer(port=_free_port())
        ls._proc = subprocess.Popen(["/bin/sleep", "30"])
        self.assertTrue(ls.unload())
        self.assertIsNone(ls._proc)
        self.assertEqual(ls.state, llama_server.STATE_STOPPED)

    # 2. foreign server on the port is refused
    def test_foreign_server_same_model_refused_and_untouched(self) -> None:
        srv, _ = _serve(FakeLlamaHandler)
        port = srv.server_address[1]
        try:
            ls = llama_server.LlamaServer(port=port, timeout=5.0)
            with self.assertRaises(RuntimeError) as ctx:
                ls.load("qwen3-1.7b.gguf", ready_timeout=1.0)
            self.assertIn("already in use", str(ctx.exception))
            self.assertEqual(ls.state, llama_server.STATE_FAILED)
            self.assertIsNone(ls._proc)  # never launched our own
            # foreign server untouched
            self.assertTrue(ls.health())
        finally:
            srv.shutdown()
            srv.server_close()

    # 3. alive-but-never-ready -> TimeoutError, child reaped
    def test_load_times_out_and_reaps_child(self) -> None:
        port = _free_port()
        ls = llama_server.LlamaServer(port=port, timeout=5.0)
        with (
            patch.object(ls, "_port_in_use", return_value=False),
            patch.object(ls, "build_command", return_value=["/bin/sleep", "30"]),
        ):
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError):
                ls.load("qwen3-1.7b.gguf", ready_timeout=0.5)
            self.assertLess(time.monotonic() - t0, 5.0)
        self.assertEqual(ls.state, llama_server.STATE_FAILED)
        self.assertIsNone(ls._proc)

    # 4. 1 MB stderr does not stall load()
    def test_one_mb_stderr_does_not_stall(self) -> None:
        port = _free_port()
        ls = llama_server.LlamaServer(port=port, timeout=30.0)
        cmd = _child_cmd(port, "qwen3-1.7b.gguf")
        try:
            with (
                patch.object(ls, "_port_in_use", return_value=False),
                patch.object(ls, "build_command", return_value=cmd),
            ):
                t0 = time.monotonic()
                self.assertTrue(ls.load("qwen3-1.7b.gguf", ready_timeout=20.0))
                elapsed = time.monotonic() - t0
            self.assertEqual(ls.state, llama_server.STATE_READY)
            self.assertLess(elapsed, 20.0, f"load stalled on stderr drain: {elapsed:.1f}s")
            self.assertLessEqual(len(ls._stderr_tail), llama_server._STDERR_TAIL_LIMIT)
        finally:
            ls.unload()

    # 5. served model must equal requested model
    def test_wrong_model_served_fails(self) -> None:
        port = _free_port()
        ls = llama_server.LlamaServer(port=port, timeout=10.0)
        cmd = _child_cmd(port, "some-other-model.gguf")  # child serves a DIFFERENT model
        try:
            with (
                patch.object(ls, "_port_in_use", return_value=False),
                patch.object(ls, "build_command", return_value=cmd),
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    ls.load("qwen3-1.7b.gguf", ready_timeout=10.0)
            self.assertIn("wrong model", str(ctx.exception))
            self.assertEqual(ls.state, llama_server.STATE_FAILED)
        finally:
            ls.unload()

    def test_right_model_served_succeeds(self) -> None:
        port = _free_port()
        ls = llama_server.LlamaServer(port=port, timeout=10.0)
        cmd = _child_cmd(port, "qwen3-1.7b.gguf")
        try:
            with (
                patch.object(ls, "_port_in_use", return_value=False),
                patch.object(ls, "build_command", return_value=cmd),
            ):
                self.assertTrue(ls.load("qwen3-1.7b.gguf", ready_timeout=10.0))
            self.assertEqual(ls.state, llama_server.STATE_READY)
        finally:
            ls.unload()

    # 6. explicit states + lock; two concurrent dispatches safe
    def test_states_and_lock_concurrent(self) -> None:
        ls = llama_server.LlamaServer(port=_free_port())
        self.assertIsInstance(ls._lock, type(threading.RLock()))
        self.assertEqual(ls.state, llama_server.STATE_STOPPED)
        errors: list[Exception] = []

        def hammer() -> None:
            try:
                for _ in range(20):
                    ls.sleep()  # nothing listening -> False, must not raise
                    self.assertIn(
                        ls.state,
                        {
                            llama_server.STATE_STOPPED,
                            llama_server.STATE_READY,
                            llama_server.STATE_SLEEPING,
                            llama_server.STATE_FAILED,
                            llama_server.STATE_STARTING,
                        },
                    )
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=hammer) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_two_concurrent_dispatches_safe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "spec.gguf").write_bytes(b"\0" * (60 * 1024 * 1024))
            candidate = {
                "name": "spec",
                "model_path": "spec.gguf",
                "quant": "q4",
                "min_ram_gb": 1.0,
                "n_ctx": 512,
                "task_shapes": ["chat"],
                "trigger_rules": [],
                "status": "execution",
            }

            class FakeBrain:
                def __init__(self) -> None:
                    self._loaded = True
                    self.ram_footprint_gb = 5.0

                def is_loaded(self) -> bool:
                    return self._loaded

                def sleep(self) -> bool:
                    self._loaded = False
                    return True

                def wake(self) -> None:
                    self._loaded = True

            def runner(spec: dict, briefing: dict):
                return dispatch_mod.Response(text="ok", resolved_at="L4.5_specialist")

            results: list = []
            errors: list = []

            def one() -> None:
                try:
                    r = dispatch_mod.dispatch(
                        {"task_shape": "chat", "intent": "hi"},
                        FakeBrain(),
                        available_ram_gb=6.0,
                        runner=runner,
                        models_root=root,
                        candidates=[candidate],
                        measure_available_ram=lambda: 6.0,
                    )
                    results.append(r)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=one) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            for r in results:
                self.assertTrue(r.responded, r.actions)

    # 7. dispatcher re-measures RAM; never counts a model that was not loaded
    def test_dispatch_remeasures_ram(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "spec.gguf").write_bytes(b"\0" * (60 * 1024 * 1024))
            candidate = {
                "name": "spec",
                "model_path": "spec.gguf",
                "quant": "q4",
                "min_ram_gb": 8.0,
                "n_ctx": 512,
                "task_shapes": ["chat"],
                "trigger_rules": [],
                "status": "execution",
            }

            class FakeBrain:
                _loaded = True
                ram_footprint_gb = 5.0

                def is_loaded(self) -> bool:
                    return self._loaded

                def sleep(self) -> bool:
                    self._loaded = False
                    return True

                def wake(self) -> None:
                    self._loaded = True

            calls: list[float] = []

            def measure() -> float:
                calls.append(1.0)
                return 9.0  # re-measured: estimate would have said 6+5=11, real is 9

            r = dispatch_mod.dispatch(
                {"task_shape": "chat", "intent": "hi"},
                FakeBrain(),
                available_ram_gb=2.0,
                runner=lambda s, b: dispatch_mod.Response(text="ok", resolved_at="L4.5"),
                models_root=root,
                candidates=[candidate],
                measure_available_ram=measure,
            )
            self.assertTrue(calls, "dispatch must re-measure RAM after sleep")
            self.assertTrue(r.responded, r.actions)  # 9.0 >= 8.0 -> loaded

    def test_dispatch_never_counts_unloaded_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "spec.gguf").write_bytes(b"\0" * (60 * 1024 * 1024))
            candidate = {
                "name": "spec",
                "model_path": "spec.gguf",
                "quant": "q4",
                "min_ram_gb": 8.0,
                "n_ctx": 512,
                "task_shapes": ["chat"],
                "trigger_rules": [],
                "status": "execution",
            }

            class FakeBrain:
                _loaded = False  # NOT loaded: nothing to reclaim
                ram_footprint_gb = 5.0

                def is_loaded(self) -> bool:
                    return False

                def sleep(self) -> bool:
                    return False

                def wake(self) -> None:
                    pass

            r = dispatch_mod.dispatch(
                {"task_shape": "chat", "intent": "hi"},
                FakeBrain(),
                available_ram_gb=2.0,
                runner=lambda s, b: dispatch_mod.Response(text="ok", resolved_at="L4.5"),
                models_root=root,
                candidates=[candidate],
                measure_available_ram=lambda: 2.0,
            )
            self.assertFalse(r.responded)
            self.assertEqual(r.reason, dispatch_mod.REASON_INSUFFICIENT_RAM)
            self.assertIn("insufficient_ram:no_reclaimable_memory", r.actions)
            self.assertFalse(r.loaded)

    # 8. NEW-08: Main Brain RAM tier re-evaluated when RAM changes
    def test_new08_tier_reevaluated_when_ram_changes(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="8GB"):
            brain = main_brain.MainBrain()
            self.assertEqual(brain.tier, "8GB")
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                changed = brain.refresh_tier()
                self.assertTrue(changed)
                self.assertEqual(brain.tier, "32GB")
                self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])
                self.assertEqual(brain.keep_alive, main_brain.MainBrain.KEEP_ALIVE["32GB"])


if __name__ == "__main__":
    unittest.main()
