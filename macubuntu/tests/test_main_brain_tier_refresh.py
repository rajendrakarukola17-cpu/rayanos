"""NEW-08: the Main Brain RAM tier must be re-evaluated when RAM changes.

Fails on main (bde26a5): MainBrain computes `self.tier` once in __init__ and
never re-reads detect_ram_tier(), so a VM/hardware RAM change after startup
keeps the old tier (and old model) forever.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg import llama_server, main_brain  # noqa: E402


class TestNew08TierRefresh(unittest.TestCase):
    def test_tier_reevaluated_when_ram_changes(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="8GB"):
            brain = main_brain.MainBrain()
            self.assertEqual(brain.tier, "8GB")
            self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["8GB"])
            # RAM changes (VM resize, hotplug): 32 GB now
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                changed = brain.refresh_tier()
                self.assertTrue(changed)
                self.assertEqual(brain.tier, "32GB")
                self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])
                self.assertEqual(brain.keep_alive, main_brain.MainBrain.KEEP_ALIVE["32GB"])

    def test_refresh_tier_no_change_returns_false(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="16GB"):
            brain = main_brain.MainBrain()
            with patch.object(llama_server, "detect_ram_tier", return_value="16GB"):
                self.assertFalse(brain.refresh_tier())
                self.assertEqual(brain.tier, "16GB")

    def test_reason_refreshes_tier(self) -> None:
        with patch.object(llama_server, "detect_ram_tier", return_value="8GB"):
            brain = main_brain.MainBrain()
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                # Real reason(): model file is absent in this sandbox, so it
                # returns an unavailable Response -- but it must first
                # re-evaluate the tier.
                resp = brain.reason({"task_shape": "chat", "intent": "hi"})
                self.assertFalse(resp.ok())
                self.assertEqual(brain.tier, "32GB")
                self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])


if __name__ == "__main__":
    unittest.main()


# --- real fake-server proof (subprocess HTTP server, no mocks on the wire) ---

import json
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

_FAKE_SERVER_SCRIPT = """
import sys, json
from http.server import BaseHTTPRequestHandler, HTTPServer
MODEL = sys.argv[2]
STATE = {"sleeping": False}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/health":
            self._json({"status": "ok"}); return
        if self.path == "/props":
            self._json({"is_sleeping": STATE["sleeping"], "model_path": MODEL}); return
        self.send_response(404); self.end_headers()
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length: self.rfile.read(length)
        if self.path == "/sleep":
            STATE["sleeping"] = True; self._json({"ok": True}); return
        if self.path == "/wake":
            STATE["sleeping"] = False; self._json({"ok": True}); return
        if self.path == "/v1/chat/completions":
            self._json({"choices": [{"message": {"role": "assistant", "content": "pong"}}]}); return
        self.send_response(404); self.end_headers()
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FakeServerTransport:
    """Implements the LlamaServer surface MainBrain uses, backed by a REAL
    child process serving REAL HTTP (no mocks on the wire)."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.model_path = ""
        self.loaded_model: str | None = None
        self._proc: subprocess.Popen | None = None
        self._script = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False).name
        with open(self._script, "w", encoding="utf-8") as fh:
            fh.write(_FAKE_SERVER_SCRIPT)

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start_ready(self, model_path) -> None:
        self.unload()
        self.model_path = str(model_path)
        self.loaded_model = str(model_path)
        self._proc = subprocess.Popen(
            [sys.executable, self._script, str(self.port), str(model_path)]
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=1) as r:
                    if r.status == 200:
                        return
            except OSError:
                pass
            time.sleep(0.05)
        raise RuntimeError("fake server did not start")

    def chat(self, messages, **kwargs):
        body = json.dumps({"model": "x", "messages": messages}).encode()
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    def served_model(self) -> str | None:
        try:
            with urllib.request.urlopen(f"{self.base_url}/props", timeout=2) as r:
                return json.loads(r.read()).get("model_path")
        except OSError:
            return None

    def is_asleep(self):
        try:
            with urllib.request.urlopen(f"{self.base_url}/props", timeout=2) as r:
                return json.loads(r.read()).get("is_sleeping")
        except OSError:
            return None

    def sleep(self) -> bool:
        req = urllib.request.Request(f"{self.base_url}/sleep", data=b"{}", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=2) as r:
                return r.status == 200 and self.is_asleep() is True
        except OSError:
            return False

    def wake(self) -> bool:
        if self.running():
            req = urllib.request.Request(f"{self.base_url}/wake", data=b"{}", method="POST")
            try:
                with urllib.request.urlopen(req, timeout=2) as r:
                    return r.status == 200 and self.is_asleep() is False
            except OSError:
                return False
        # cold server: start it with the model we were last asked to serve
        if not self.model_path:
            return False
        self.start_ready(self.model_path)
        return True

    def unload(self) -> bool:
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
        return True


class TestNew08RealFakeServer(unittest.TestCase):
    def _brain_with_fake_server(self, tier: str):
        with patch.object(llama_server, "detect_ram_tier", return_value=tier):
            brain = main_brain.MainBrain()
        brain._server = _FakeServerTransport()
        return brain

    def test_next_load_after_refresh_serves_new_model(self) -> None:
        # 16GB (keep_alive=600) so the server stays resident after reason()
        brain = self._brain_with_fake_server("16GB")
        transport = brain._server
        # the GGUF files are not present in this sandbox; only the filesystem
        # check is stubbed -- tier detection, refresh and serving are real.
        fake_resolve = lambda model_path: Path(model_path)  # noqa: E731
        try:
            with (
                patch.object(llama_server, "detect_ram_tier", return_value="16GB"),
                patch.object(main_brain, "_resolve_model", fake_resolve),
            ):
                resp = brain.reason({"task_shape": "chat", "intent": "hi"})
            self.assertTrue(resp.ok(), resp)
            self.assertEqual(transport.loaded_model, main_brain.MainBrain.MODELS["16GB"])
            self.assertEqual(transport.served_model(), main_brain.MainBrain.MODELS["16GB"])

            # host RAM changes 16GB -> 32GB; brain must pick up the new tier
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                self.assertTrue(brain.refresh_tier())
            self.assertEqual(brain.tier, "32GB")
            self.assertEqual(brain.model_path, main_brain.MainBrain.MODELS["32GB"])

            # (a) wake path: sleep, refresh, wake -> the woken server must be
            #     reloaded with the NEW model, not the stale one
            self.assertTrue(brain.sleep())
            with patch.object(llama_server, "detect_ram_tier", return_value="32GB"):
                brain.refresh_tier()
            brain.wake()
            self.assertTrue(brain.is_loaded())
            self.assertEqual(transport.served_model(), main_brain.MainBrain.MODELS["32GB"])

            # (b) cold-load path: server fully down; the NEXT load serves NEW model
            transport.unload()
            with (
                patch.object(llama_server, "detect_ram_tier", return_value="32GB"),
                patch.object(main_brain, "_resolve_model", fake_resolve),
            ):
                resp = brain.reason({"task_shape": "chat", "intent": "hi"})
            self.assertTrue(resp.ok(), resp)
            self.assertEqual(transport.loaded_model, main_brain.MainBrain.MODELS["32GB"])
            self.assertEqual(transport.served_model(), main_brain.MainBrain.MODELS["32GB"])
            self.assertEqual(resp.metadata["tier"], "32GB")
        finally:
            transport.unload()

    def test_dispatch_refreshes_tier_before_ram_decision(self) -> None:
        """refresh_tier() runs at dispatch() entry, before the RAM comparison;
        the stale tier's footprint must never be counted."""
        from celina_pkg import dispatch as dispatch_mod

        calls: list[str] = []

        class FakeBrain:
            def __init__(self) -> None:
                self.tier = "8GB"
                self._loaded = True

            def refresh_tier(self) -> bool:
                calls.append("refresh_tier")
                self.tier = "32GB"  # RAM grew: footprint 5.1 -> 18.1
                return True

            def is_loaded(self) -> bool:
                return self._loaded

            def sleep(self) -> bool:
                calls.append("sleep")
                self._loaded = False
                return True

            def wake(self) -> None:
                self._loaded = True

            @property
            def ram_footprint_gb(self) -> float:
                calls.append(f"footprint({self.tier})")
                return main_brain.MainBrain.MODEL_RAM_GB[self.tier]

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "spec.gguf").write_bytes(b"\0" * (60 * 1024 * 1024))
            candidate = {
                "name": "spec",
                "model_path": "spec.gguf",
                "quant": "q4",
                "min_ram_gb": 20.0,
                "n_ctx": 512,
                "task_shapes": ["chat"],
                "trigger_rules": [],
                "status": "execution",
            }
            brain = FakeBrain()
            runner_calls: list[str] = []

            def runner(spec, briefing):
                runner_calls.append("runner")
                return dispatch_mod.Response(text="ok", resolved_at="L4.5")

            r = dispatch_mod.dispatch(
                {"task_shape": "chat", "intent": "hi"},
                brain,
                available_ram_gb=2.0,  # 2 + stale 5.1 = 7.1 < 20 would refuse; 2 + 18.1 = 20.1 >= 20 loads
                runner=runner,
                models_root=root,
                candidates=[candidate],
                measure_available_ram=None,  # force the footprint-estimate path
            )
        # refresh ran first, and the footprint read was the NEW tier's
        self.assertEqual(calls[0], "refresh_tier")
        self.assertIn("footprint(32GB)", calls)
        self.assertNotIn("footprint(8GB)", calls)
        self.assertTrue(r.responded, r.actions)
        self.assertEqual(runner_calls, ["runner"])
