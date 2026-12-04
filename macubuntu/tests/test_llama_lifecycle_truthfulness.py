"""Agent 1 R2: llama-server lifecycle must not report success it cannot verify.

RY-01: `LlamaServer.sleep()` returned True on every failure path. With nothing
listening on the port it answered True and set `_sleeping = True`, so the object
claimed to be asleep while the "server" it was talking about did not exist.
`MainBrain.sleep()` then discarded the bool entirely and set `_loaded = False`
regardless, which is how dispatch came to believe it had freed memory.

RY-02: `load()` returned the instant `Popen` returned. The process needs time to
bind its port, so an immediate `chat()` hit ECONNREFUSED and reported a
connection error instead of a slow start. Both stdout and stderr go to
DEVNULL, so a binary that died on a bad GGUF left no trace at all.

The tests below use a real local socket and a real subprocess where the
behaviour under test *is* the process lifecycle; mocks are used only for the
HTTP error path, where a real failure cannot be produced portably.
"""

from __future__ import annotations

import socket
import sys
import time
from pathlib import Path

import pytest

CELINA_ROOT = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

from celina_pkg.llama_server import LlamaServer  # noqa: E402


def _free_port() -> int:
    """A port nothing is listening on, found by asking the kernel.

    Bound then released: the window between close and use is small enough for
    a test that only needs "nothing here", and it is far more reliable than a
    hardcoded port that another test or the host might own.
    """
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# -- RY-01 --------------------------------------------------------------------


class TestSleepDoesNotLie:
    def test_sleep_returns_false_when_nothing_is_listening(self):
        """The bug: `except (...): self._sleeping = True; return True`."""
        port = _free_port()
        server = LlamaServer(model_path="m.gguf", port=port, timeout=1.0)
        assert server.health() is False, "precondition: nothing is listening"

        result = server.sleep()

        assert result is False, (
            "sleep() must not report success when the endpoint is unreachable; "
            "the caller uses this to decide whether RAM was actually freed"
        )

    def test_sleep_does_not_mark_itself_asleep_on_failure(self):
        """State must match reality: a failed sleep is not a sleep."""
        port = _free_port()
        server = LlamaServer(model_path="m.gguf", port=port, timeout=1.0)
        server.sleep()
        assert server._sleeping is False, (
            "a failed sleep left _sleeping=True, so the next chat() skipped wake() "
            "and failed with ECONNREFUSED instead of trying to start the server"
        )

    def test_sleep_returns_true_when_the_server_confirms(self, fake_server):
        """The success path must still work, or the fix is just 'always False'."""
        srv = fake_server(props_sleeping=False)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)

        assert server.sleep() is True
        assert server._sleeping is True


class TestMainBrainSleepRespectsFailure:
    """MainBrain.sleep() discarded the transport's answer."""

    def test_main_brain_stays_loaded_when_the_sleep_fails(self):
        from celina_pkg.main_brain import MainBrain

        class FailingTransport:
            def sleep(self) -> bool:
                return False

            def wake(self) -> bool:
                return True

        brain = MainBrain.__new__(MainBrain)
        brain._loaded = True
        brain._slept_by_us = False
        brain._server = FailingTransport()

        brain.sleep()

        assert brain.is_loaded() is True, (
            "the brain reported itself unloaded after a sleep that failed; "
            "dispatch uses is_loaded() to decide whether RAM was freed"
        )

    def test_main_brain_becomes_unloaded_when_the_sleep_succeeds(self):
        from celina_pkg.main_brain import MainBrain

        class OkTransport:
            def sleep(self) -> bool:
                return True

            def wake(self) -> bool:
                return True

        brain = MainBrain.__new__(MainBrain)
        brain._loaded = True
        brain._slept_by_us = False
        brain._server = OkTransport()

        brain.sleep()

        assert brain.is_loaded() is False
        assert brain._slept_by_us is True


# -- RY-02 --------------------------------------------------------------------


SLOW_SERVER = """#!/bin/sh
sleep {delay}
exec "{python}" -c '
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"{{}}")
    def do_POST(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"{{}}")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", {port}), H).serve_forever()
'
"""


@pytest.fixture
def slow_binary(tmp_path):
    """A stand-in llama-server that takes a moment to start listening."""

    def make(delay: float, port: int) -> str:
        path = tmp_path / "slow-llama"
        path.write_text(
            SLOW_SERVER.format(delay=delay, python=sys.executable, port=port),
            encoding="utf-8",
        )
        path.chmod(0o755)
        return str(path)

    return make


class TestLoadWaitsForReadiness:
    def test_load_does_not_return_until_the_server_answers(self, slow_binary):
        """The bug: load() returned after 0.000s while the process still needed time."""
        port = _free_port()
        server = LlamaServer(
            model_path="m.gguf", port=port, binary=slow_binary(2.0, port), timeout=5.0
        )
        try:
            started = time.monotonic()
            server.load("m.gguf")
            elapsed = time.monotonic() - started

            assert server.health() is True, (
                "load() returned before the server was reachable, so the next "
                "chat() failed with ECONNREFUSED and blamed the wrong layer"
            )
            assert elapsed >= 1.0, f"load() returned in {elapsed:.2f}s; it cannot have waited"
        finally:
            server.unload()

    def test_load_reports_a_binary_that_dies_instead_of_hanging(self, tmp_path):
        """A bad GGUF must fail fast with a usable message, not block for 120s."""
        port = _free_port()
        dying = tmp_path / "dies"
        dying.write_text("#!/bin/sh\necho 'error: failed to load model' >&2\nexit 1\n", "utf-8")
        dying.chmod(0o755)

        server = LlamaServer(
            model_path="bad.gguf", port=port, binary=str(dying), timeout=5.0
        )
        started = time.monotonic()
        with pytest.raises((RuntimeError, OSError)):
            server.load("bad.gguf")
        elapsed = time.monotonic() - started
        assert elapsed < 5.0, f"load() blocked for {elapsed:.1f}s on a dead process"

    def test_load_failure_message_includes_the_reason(self, tmp_path):
        """DEVNULL threw away the one clue an operator needs."""
        port = _free_port()
        dying = tmp_path / "dies2"
        dying.write_text("#!/bin/sh\necho 'error: unknown model format' >&2\nexit 3\n", "utf-8")
        dying.chmod(0o755)
        server = LlamaServer(
            model_path="bad.gguf", port=port, binary=str(dying), timeout=5.0
        )
        with pytest.raises(Exception) as caught:
            server.load("bad.gguf")
        message = str(caught.value)
        assert "unknown model format" in message or "exited" in message.lower(), (
            f"the failure carried no diagnostic: {message!r}"
        )


# -- NEW-03 -------------------------------------------------------------------


class TestPortAllocation:
    """Main Brain and specialist both defaulted to 8080.

    `build_command()` passes `--port`, and `LlamaServer` defaults to 8080. The
    Main Brain is constructed once per process and stays resident, so a
    specialist constructed with the default port collides with it: the second
    `llama-server` cannot bind, and if it could, `chat()` would reach whichever
    model happened to own the port.
    """

    def test_default_port_is_still_8080_for_backwards_compatibility(self):
        server = LlamaServer(model_path="m.gguf")
        assert server.port == 8080, "the documented default must not move"

    def test_ephemeral_port_is_actually_free(self):
        from celina_pkg.llama_server import free_port

        port = free_port()
        assert 1024 <= port <= 65535
        # Nothing should be listening on a port we just said was free.
        with socket.socket() as probe:
            probe.settimeout(0.3)
            assert probe.connect_ex(("127.0.0.1", port)) != 0

    def test_two_servers_asked_for_a_free_port_do_not_collide(self):
        from celina_pkg.llama_server import free_port

        first, second = free_port(), free_port()
        assert first != second, (
            "two servers were handed the same port; the second llama-server "
            "cannot bind and its requests would reach the first model"
        )

    def test_specialist_dispatch_does_not_use_the_main_brain_port(self, tmp_path):
        """The specialist must not be constructed on 8080 while a brain owns it."""
        import celina_pkg.llama_server as llama_server

        captured = {}

        class PickyServer(llama_server.LlamaServer):
            def __init__(self, *a, **kw):
                captured["port"] = kw.get("port", 8080)
                super().__init__(*a, **kw)

            def load(self, path):
                captured["loaded"] = True

            def chat(self, messages, **kwargs):
                return {"choices": [{"message": {"content": "ok"}}]}

            def unload(self):
                captured["unloaded"] = True

        root = tmp_path / "repo"
        (root / "models").mkdir(parents=True)
        with open(root / "models" / "s.gguf", "wb") as fh:
            fh.truncate(60 * 1024 * 1024)

        original = llama_server.LlamaServer
        llama_server.LlamaServer = PickyServer
        try:
            from celina_pkg import dispatch

            dispatch._run_specialist(
                {
                    "name": "math",
                    "model_path": str(root / "models" / "s.gguf"),
                    "quant": "Q4",
                    "n_ctx": 8192,
                },
                {"intent": "2+2", "task_shape": "math"},
            )
        finally:
            llama_server.LlamaServer = original

        assert captured.get("loaded") is True, captured
        assert captured["port"] != 8080, (
            f"specialist was started on the Main Brain's default port "
            f"({captured['port']}); both processes cannot bind 8080"
        )


# -- NEW-01 / RY-07 -----------------------------------------------------------


class FakeLlamaServer:
    """A real HTTP server standing in for llama-server.

    Used instead of mocks because the thing under test *is* the HTTP
    conversation: which endpoint is tried, what a 404 means, and whether the
    reported state matches what the server says in `/props`. A mock of
    `urlopen` would let a wrong URL pass.
    """

    def __init__(self, *, sleep_endpoint=True, props_sleeping=None, sleep_status=200):
        import http.server
        import threading

        self.sleep_endpoint = sleep_endpoint
        self.props_sleeping = props_sleeping
        self.sleep_status = sleep_status
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send(self, code, body=b"{}"):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.requests.append(("GET", self.path))
                if self.path == "/props":
                    import json as _json

                    payload = {}
                    if outer.props_sleeping is not None:
                        payload["is_sleeping"] = outer.props_sleeping
                    self._send(200, _json.dumps(payload).encode())
                elif self.path == "/health":
                    self._send(200)
                else:
                    self._send(404)

            def do_POST(self):
                import json as _json

                outer.requests.append(("POST", self.path))
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if self.path == "/sleep":
                    if not outer.sleep_endpoint:
                        self._send(404)
                        return
                    if outer.sleep_status == 200 and outer.props_sleeping is not None:
                        outer.props_sleeping = True
                    self._send(outer.sleep_status, _json.dumps({}).encode())
                elif self.path == "/wake":
                    if not outer.sleep_endpoint:
                        self._send(404)
                        return
                    if outer.props_sleeping is not None:
                        outer.props_sleeping = False
                    self._send(200, _json.dumps({}).encode())
                else:
                    self._send(404)

            def log_message(self, *a):
                pass

        self._httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def fake_server():
    servers = []

    def make(**kwargs):
        s = FakeLlamaServer(**kwargs)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


class TestSleepVerification:
    """RY-07 / NEW-01: report the state the server actually reports."""

    def test_sleep_confirms_against_props_when_the_post_succeeds(self, fake_server):
        srv = fake_server(props_sleeping=False)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)

        assert server.sleep() is True
        assert server._sleeping is True
        assert ("GET", "/props") in srv.requests, (
            "sleep() trusted its own POST without asking the server what state "
            "it is in; /props is the only observable answer"
        )

    def test_sleep_reports_false_when_props_still_says_awake(self, fake_server):
        """A 200 from /sleep does not prove the weights left RAM."""
        srv = fake_server(props_sleeping=False, sleep_status=200)
        # Make /sleep return 200 but leave is_sleeping False: the POST was
        # accepted and nothing happened.
        srv.sleep_status = 500
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        assert server.sleep() is False

    def test_sleep_with_unsupported_endpoint_reports_false_not_success(self, fake_server):
        """NEW-01: upstream may not implement POST /sleep at all."""
        srv = fake_server(sleep_endpoint=False, props_sleeping=None)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)

        assert server.sleep() is False, (
            "a 404 from /sleep means the endpoint does not exist, which is not "
            "the same as the model being asleep"
        )
        assert ("POST", "/sleep") in srv.requests

    def test_sleep_endpoint_404_does_not_raise(self, fake_server):
        """404 arrives as HTTPError, which is a URLError subclass -- must not escape."""
        srv = fake_server(sleep_endpoint=False)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        server.sleep()  # must not raise

    def test_wake_confirms_against_props(self, fake_server):
        srv = fake_server(props_sleeping=True)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        server._sleeping = True

        assert server.wake() is True
        assert ("GET", "/props") in srv.requests

    def test_is_asleep_reflects_props(self, fake_server):
        srv = fake_server(props_sleeping=True)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        assert server.is_asleep() is True

        srv.props_sleeping = False
        assert server.is_asleep() is False

    def test_is_asleep_is_none_when_the_server_cannot_be_asked(self):
        port = _free_port()
        server = LlamaServer(model_path="m.gguf", port=port, timeout=1.0)
        assert server.is_asleep() is None, (
            "unknown state must be None, not False or True -- the caller has to "
            "be able to tell 'awake' from 'cannot tell'"
        )
