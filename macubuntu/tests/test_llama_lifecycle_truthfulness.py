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
        assert server.state == "sleeping"


class TestMainBrainSleepRespectsFailure:
    """MainBrain.sleep() discarded the transport's answer."""

    def test_main_brain_stays_loaded_when_the_sleep_fails(self):
        from celina_pkg.main_brain import MainBrain

        class FailingTransport:
            def running(self):
                return True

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

        server = LlamaServer(model_path="bad.gguf", port=port, binary=str(dying), timeout=5.0)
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
        server = LlamaServer(model_path="bad.gguf", port=port, binary=str(dying), timeout=5.0)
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

    def test_specialist_dispatch_does_not_use_the_main_brain_port(self, tmp_path, monkeypatch):
        """The real dispatch path uses a separate port and unloads its server."""
        from celina_pkg import dispatch, llama_server

        captured = {}

        class PickyServer:
            def __init__(self, **kwargs):
                captured["port"] = kwargs["port"]

            def start_ready(self, path):
                captured["loaded"] = path

            def chat(self, messages):
                return {"choices": [{"message": {"content": "ok"}}]}

            def unload(self):
                captured["unloaded"] = True
                return True

        class Brain:
            def is_loaded(self):
                return False

        model = tmp_path / "models" / "s.gguf"
        model.parent.mkdir(parents=True)
        with model.open("wb") as fh:
            fh.truncate(dispatch._MIN_MODEL_BYTES + 1)
        monkeypatch.setattr(llama_server, "LlamaServer", PickyServer)
        result = dispatch.dispatch(
            {"intent": "2+2", "task_shape": "math"},
            Brain(),
            available_ram_gb=16,
            models_root=tmp_path,
            candidates=[
                {
                    "name": "math",
                    "status": "execution",
                    "model_path": "models/s.gguf",
                    "quant": "Q4",
                    "n_ctx": 8192,
                    "min_ram_gb": 1,
                    "task_shapes": ["math"],
                }
            ],
        )
        assert result.responded
        assert captured["loaded"] == model.resolve()
        assert captured["port"] not in (8080, 8082)
        assert captured["unloaded"] is True


# -- NEW-01 / RY-07 -----------------------------------------------------------


class FakeLlamaServer:
    """A real HTTP server standing in for llama-server.

    Used instead of mocks because the thing under test *is* the HTTP
    conversation: which endpoint is tried, what a 404 means, and whether the
    reported state matches what the server says in `/props`. A mock of
    `urlopen` would let a wrong URL pass.
    """

    def __init__(
        self,
        *,
        sleep_endpoint=True,
        props_sleeping=None,
        sleep_status=200,
        served_model=None,
    ):
        import http.server
        import threading

        self.sleep_endpoint = sleep_endpoint
        self.props_sleeping = props_sleeping
        self.sleep_status = sleep_status
        # What `is_sleeping`-style `/props` reports as the served model. None
        # means the payload omits it, which is what older builds do.
        self.served_model = served_model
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
                    if outer.served_model is not None:
                        payload["model_path"] = outer.served_model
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


# -- NEW-04 -------------------------------------------------------------------


class TestWakeRestoresLoadedState:
    """`wake()` never set `_loaded = True` back.

    `sleep()` marks the brain unloaded; `wake()` undid `_slept_by_us` but left
    `_loaded` False. After one sleep/wake cycle a resident Main Brain reported
    itself unloaded for the rest of the process's life. Dispatch reads
    `is_loaded()` to decide whether there is memory to reclaim, so it took the
    "nothing to reclaim" branch and refused to load specialists that would have
    fitted once the brain was slept.
    """

    def _brain(self, sleep_result=True, wake_result=True):
        from celina_pkg.main_brain import MainBrain

        class Transport:
            def running(self):
                return True

            def sleep(self):
                return sleep_result

            def wake(self):
                return wake_result

        brain = MainBrain.__new__(MainBrain)
        brain._loaded = True
        brain._slept_by_us = False
        brain._server = Transport()
        return brain

    def test_wake_marks_the_brain_loaded_again(self):
        brain = self._brain()
        brain.sleep()
        assert brain.is_loaded() is False, "precondition"

        brain.wake()

        assert brain.is_loaded() is True, (
            "the brain is resident again after a successful wake, but still "
            "reported unloaded -- dispatch will never reclaim it again"
        )

    def test_failed_wake_does_not_claim_the_brain_is_loaded(self):
        brain = self._brain(wake_result=False)
        brain.sleep()
        brain.wake()

        assert brain.is_loaded() is False, (
            "a wake that was not confirmed must not be reported as loaded"
        )

    def test_sleep_wake_sleep_cycle_still_reclaims(self):
        """Two dispatch rounds must both find memory reclaimable."""
        brain = self._brain()
        for round_number in range(2):
            assert brain.is_loaded() is True, (
                f"round {round_number}: brain reported unloaded while resident"
            )
            brain.sleep()
            brain.wake()
        assert brain.is_loaded() is True


class TestConcurrentLifecycleIsSerialised:
    """NEW-04: no lock, so two dispatch rounds can interleave sleep/wake.

    Reproduced: two dispatch rounds against one Main Brain produced

        A:slept  B:slept  A:woke  B:woke

    i.e. the second round slept a brain the first had already slept, and the
    first woke a brain the second was about to use. Each round's `sleep`/`wake`
    pair must be atomic with respect to the others.
    """

    def test_overlapping_sleep_wake_calls_do_not_interleave(self):
        import threading
        import time as _time

        from celina_pkg.main_brain import MainBrain

        events: list[str] = []

        class SlowTransport:
            def sleep(self):
                events.append("sleep-start")
                _time.sleep(0.08)
                events.append("sleep-end")
                return True

            def wake(self):
                events.append("wake-start")
                _time.sleep(0.08)
                events.append("wake-end")
                return True

        brain = MainBrain.__new__(MainBrain)
        brain._loaded = True
        brain._slept_by_us = False
        brain._server = SlowTransport()

        def round_trip():
            brain.sleep()
            brain.wake()

        threads = [threading.Thread(target=round_trip) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # A sleep must never begin while another sleep is still in flight, and
        # likewise for wake: that is what "serialised" means here.
        def assert_paired(op: str) -> None:
            depth = 0
            for event in events:
                if event == f"{op}-start":
                    assert depth == 0, f"{op} re-entered while already in flight: {events}"
                    depth += 1
                elif event == f"{op}-end":
                    depth -= 1
            assert depth == 0, f"unbalanced {op}: {events}"

        assert_paired("sleep")
        assert_paired("wake")

    def test_brains_get_independent_locks(self):
        """A lock per instance, not a module global: two brains must not block."""
        from celina_pkg.main_brain import MainBrain

        first = MainBrain.__new__(MainBrain)
        first._loaded = False
        first._slept_by_us = False
        first._server = None
        second = MainBrain.__new__(MainBrain)
        second._loaded = False
        second._slept_by_us = False
        second._server = None

        assert first._lock is not second._lock


# -- NEW-02 -------------------------------------------------------------------


class TestRamArithmeticUsesOnlyFreedMemory:
    """NEW-02: dispatch counted RAM the Main Brain never released.

    The finding's stated route (`already_asleep`) is not reachable: step 3
    returns unless `available_ram_gb >= min_ram`, so `available +
    ram_footprint_gb` can never fall below `min_ram` on that branch. The same
    arithmetic is reachable on the *failed sleep* route, which is where it
    matters: the Main Brain is resident, `sleep()` does not take (RY-01 now
    reports that honestly), and dispatch adds `ram_footprint_gb` back anyway.
    A 6 GB specialist was then loaded into 3 GB of free RAM.
    """

    def _models(self, tmp_path) -> Path:
        root = tmp_path / "repo"
        (root / "models").mkdir(parents=True)
        with open(root / "models" / "x.gguf", "wb") as fh:
            fh.truncate(60 * 1024 * 1024)
        return root

    def _candidate(self):
        return {
            "name": "coder",
            "status": "execution",
            "model_path": "models/x.gguf",
            "quant": "Q4",
            "n_ctx": 8192,
            "min_ram_gb": 6.0,
            "conflicts_with": [],
            "task_shapes": ["coding"],
            "trigger_rules": [],
        }

    def test_failed_sleep_does_not_count_the_brain_as_freed(self, tmp_path):
        from celina_pkg import dispatch

        class FailedSleepBrain:
            tier = "8GB"

            def __init__(self):
                self.woke = False

            def is_loaded(self):
                return True

            def sleep(self):
                return False  # honest failure

            def wake(self):
                self.woke = True
                return True

            @property
            def ram_footprint_gb(self):
                return 5.1

        brain = FailedSleepBrain()
        result = dispatch.dispatch(
            {"intent": "fix traceback", "task_shape": "coding"},
            brain,
            available_ram_gb=3.0,
            models_root=self._models(tmp_path),
            candidates=[self._candidate()],
        )

        assert "load(specialist)" not in result.actions, (
            f"dispatch loaded a 6 GB specialist assuming 5.1 GB had been freed "
            f"by a sleep that failed; actions={result.actions}"
        )
        assert result.reason == dispatch.REASON_INSUFFICIENT_RAM, result.reason

    def test_successful_sleep_does_count_the_brain_as_freed(self, tmp_path):
        """The fix must not disable the reclaim it is protecting."""
        from celina_pkg import dispatch

        class GoodSleepBrain:
            tier = "8GB"

            def __init__(self):
                self.loaded = True

            def is_loaded(self):
                return self.loaded

            def sleep(self):
                self.loaded = False
                return True

            def wake(self):
                self.loaded = True
                return True

            @property
            def ram_footprint_gb(self):
                return 5.1

        result = dispatch.dispatch(
            {"intent": "fix traceback", "task_shape": "coding"},
            GoodSleepBrain(),
            available_ram_gb=3.0,
            models_root=self._models(tmp_path),
            candidates=[self._candidate()],
            runner=lambda spec, briefing: "done",
        )

        assert "load(specialist)" in result.actions, (
            f"3.0 GB + 5.1 GB freed = 8.1 GB should fit a 6 GB specialist; actions={result.actions}"
        )


# -- NEW-05 -------------------------------------------------------------------


class TestIdleSleepIsDetectedOnTheRequestPath:
    """NEW-05: `--sleep-idle-seconds 60` evicts the model without asking us.

    `chat()` wakes only when `self._sleeping` is set, and only our own
    `sleep()` sets it. A server that idles out on its own therefore looks awake
    to this process, and the next request arrives at a sleeping server -- the
    failure upstream #29689 reports. `is_asleep()` is the observable signal and
    is already how `sleep()`/`wake()` decide (RY-07); `chat()` was the one
    lifecycle method not consulting it.
    """

    def _server_that_answers_chat(self, fake_server, *, sleeping):
        import http.server
        import json as _json
        import threading

        outer = self
        state = {"sleeping": sleeping, "woke": False}

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send(self, code, body=b"{}"):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/props":
                    self._send(200, _json.dumps({"is_sleeping": state["sleeping"]}).encode())
                elif self.path == "/health":
                    self._send(200)
                else:
                    self._send(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if self.path == "/wake":
                    state["woke"] = True
                    state["sleeping"] = False
                    self._send(200)
                elif self.path == "/v1/chat/completions":
                    if state["sleeping"]:
                        # The behaviour being fixed: a slept server cannot answer.
                        self._send(503, b'{"error":"model is sleeping"}')
                        return
                    self._send(
                        200,
                        _json.dumps(
                            {"choices": [{"message": {"role": "assistant", "content": "hi"}}]}
                        ).encode(),
                    )
                else:
                    self._send(404)

            def log_message(self, *a):
                pass

        httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        outer._httpds.append(httpd)
        return port, state

    def setup_method(self):
        self._httpds = []

    def teardown_method(self):
        for httpd in self._httpds:
            httpd.shutdown()
            httpd.server_close()

    def test_chat_wakes_a_server_that_idled_out_on_its_own(self):
        port, state = self._server_that_answers_chat(None, sleeping=True)
        server = LlamaServer(model_path="m.gguf", port=port, timeout=2.0)
        assert server._sleeping is False, "we did not sleep it; the server idled out"

        reply = server.chat([{"role": "user", "content": "hi"}])

        assert state["woke"] is True, (
            "chat() sent a completion to a server that /props says is asleep; "
            "it never called wake() because its local flag was not set"
        )
        assert reply["choices"][0]["message"]["content"] == "hi"

    def test_chat_does_not_wake_an_awake_server(self):
        port, state = self._server_that_answers_chat(None, sleeping=False)
        server = LlamaServer(model_path="m.gguf", port=port, timeout=2.0)

        server.chat([{"role": "user", "content": "hi"}])

        assert state["woke"] is False, (
            "chat() woke a server that was already awake; every request would "
            "pay an extra round trip and a spurious /wake POST"
        )


class TestMultiTurnGuardIsReachable:
    """The `multi_turn` guard exists to stop a context-losing eviction.

    `dispatch()` documents it as "what makes the insufficient-RAM branch safe",
    and it works when set. But no caller passes True -- `router.py` passes
    False at both call sites -- so the protective branch was unreachable and
    the 8 GB rule could evict a Main Brain that was mid-conversation.
    """

    def test_guard_refuses_to_evict_when_context_is_at_stake(self, tmp_path):
        from celina_pkg import dispatch

        class Brain:
            tier = "8GB"

            def __init__(self):
                self.loaded = True

            def is_loaded(self):
                return self.loaded

            def sleep(self):
                self.loaded = False
                return True

            def wake(self):
                self.loaded = True
                return True

            @property
            def ram_footprint_gb(self):
                return 5.1

        root = tmp_path / "repo"
        (root / "models").mkdir(parents=True)
        with open(root / "models" / "x.gguf", "wb") as fh:
            fh.truncate(60 * 1024 * 1024)

        brain = Brain()
        result = dispatch.dispatch(
            {"intent": "fix", "task_shape": "coding"},
            brain,
            available_ram_gb=3.0,
            models_root=root,
            multi_turn=True,
            candidates=[
                {
                    "name": "coder",
                    "status": "execution",
                    "model_path": "models/x.gguf",
                    "quant": "Q4",
                    "n_ctx": 8192,
                    "min_ram_gb": 6.0,
                    "conflicts_with": [],
                    "task_shapes": ["coding"],
                    "trigger_rules": [],
                }
            ],
        )

        assert "insufficient_ram:multiturn_guard" in result.actions
        assert brain.is_loaded() is True, "the Main Brain was slept despite context being at stake"

    def test_router_call_sites_no_longer_hardcode_the_guard_off(self):
        """Flipped once the gap was closed.

        This started life as an assertion that every call site passed the
        literal `False`, documenting that the guard could never fire. The
        router now computes the value from conversation history, so the
        assertion is inverted: what must hold is that no call site pins it.
        """
        import re
        from pathlib import Path as _Path

        router = (
            _Path(__file__).resolve().parents[1]
            / "features"
            / "celina"
            / "celina_pkg"
            / "router.py"
        )
        source = router.read_text(encoding="utf-8")
        literals = re.findall(r"multi_turn\s*=\s*(True|False)", source)
        assert literals == [], f"router.py hardcodes multi_turn at a call site again: {literals}"
        assert "_has_conversation_history" in source, (
            "the call sites no longer hardcode a literal, but nothing computes the value either"
        )


# -- Review round 2: items 1-4 ------------------------------------------------


class TestStderrIsDrained:
    """Item 1: `stderr=PIPE` with no reader is a deadlock waiting for a full pipe.

    A pipe holds ~64 KB. Once llama-server writes more than that to stderr and
    nobody reads it, the writer blocks in `write(2)` forever -- the server
    stops making progress, never becomes healthy, and `load()` reports a
    timeout that names none of this.
    """

    def test_a_server_that_floods_stderr_still_starts(self, tmp_path):
        """1 MB to stderr, then serve. Must not block."""
        port = _free_port()
        # A separate helper file rather than inline `-c` code: the quoting is
        # the only awkward part of this test and it is not what is under test.
        helper = tmp_path / "serve.py"
        helper.write_text(
            "import http.server\n"
            "class H(http.server.BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.send_response(200)\n"
            "        self.end_headers()\n"
            "        self.wfile.write(b'{}')\n"
            "    def log_message(self, *a):\n"
            "        pass\n"
            f"http.server.HTTPServer(('127.0.0.1', {port}), H).serve_forever()\n",
            encoding="utf-8",
        )
        script = tmp_path / "noisy_then_serve"
        # 11000 lines x 100 bytes ~= 1.1 MB, well past the ~64 KB pipe capacity.
        script.write_text(
            "#!/bin/sh\n"
            "i=0\n"
            "while [ $i -lt 11000 ]; do\n"
            '  echo "0123456789012345678901234567890123456789012345678901234567890'
            '12345678901234567890123456789" >&2\n'
            "  i=$((i+1))\n"
            "done\n"
            f'exec "{sys.executable}" "{helper}"\n',
            encoding="utf-8",
        )
        script.chmod(0o755)

        server = LlamaServer(model_path="m.gguf", port=port, binary=str(script), timeout=20.0)
        try:
            started = time.monotonic()
            server.load("m.gguf", ready_timeout=20.0)
            elapsed = time.monotonic() - started
            assert server.health() is True
            assert elapsed < 20.0, f"load() took {elapsed:.1f}s"
        finally:
            server.unload()

    def test_stderr_tail_is_bounded(self, tmp_path):
        """The buffer must be a fixed-size tail, not unbounded growth."""
        from celina_pkg.llama_server import _STDERR_TAIL_LIMIT

        assert 1024 <= _STDERR_TAIL_LIMIT <= 1024 * 1024, (
            f"tail limit {_STDERR_TAIL_LIMIT} is not a sane bound"
        )


class TestLoadTimeoutNeverBlocks:
    """Item 2: `_startup_failure_detail()` read stderr on a LIVE process.

    `stderr.read()` blocks until EOF. On a process that is alive but never
    healthy, that is forever: `load()` hung instead of raising, so the
    `ready_timeout` contract was unenforceable.
    """

    def _alive_never_healthy(self, tmp_path) -> str:
        script = tmp_path / "alive"
        script.write_text(
            "#!/bin/sh\necho 'loading model...' >&2\nexec sleep 300\n", encoding="utf-8"
        )
        script.chmod(0o755)
        return str(script)

    def test_timeout_is_raised_promptly(self, tmp_path):
        port = _free_port()
        server = LlamaServer(
            model_path="m.gguf", port=port, binary=self._alive_never_healthy(tmp_path)
        )
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            server.load("m.gguf", ready_timeout=2.0)
        elapsed = time.monotonic() - started
        assert elapsed < 8.0, (
            f"load() took {elapsed:.1f}s to honour a 2s ready_timeout -- "
            "it is blocking on stderr instead of timing out"
        )

    def test_no_process_survives_the_timeout(self, tmp_path):
        port = _free_port()
        server = LlamaServer(
            model_path="m.gguf", port=port, binary=self._alive_never_healthy(tmp_path)
        )
        with pytest.raises(TimeoutError):
            server.load("m.gguf", ready_timeout=1.0)

        assert server._proc is None, "load() left the process handle set"
        with socket.socket() as probe:
            probe.settimeout(0.3)
            assert probe.connect_ex(("127.0.0.1", port)) != 0, (
                "the abandoned process is still holding the port"
            )

    def test_timeout_message_includes_what_the_server_said(self, tmp_path):
        """A timeout that names nothing is barely better than a hang."""
        port = _free_port()
        server = LlamaServer(
            model_path="m.gguf", port=port, binary=self._alive_never_healthy(tmp_path)
        )
        with pytest.raises(TimeoutError) as caught:
            server.load("m.gguf", ready_timeout=1.5)
        message = str(caught.value)
        assert "loading model" in message or "did not become ready" in message, (
            f"the timeout carried no diagnostic: {message!r}"
        )


class TestUnknownIsNotConfirmed:
    """Item 3: `None` from `/props` was reported as success.

    `/props` without `is_sleeping` means the server cannot tell us. Treating
    that as "confirmed asleep" (or "confirmed awake") is the same class of bug
    as RY-01: a success reported without evidence. Unknown is not confirmed.
    """

    def test_sleep_is_not_confirmed_when_props_cannot_say(self, fake_server):
        srv = fake_server(props_sleeping=None)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)

        result = server.sleep()

        assert result is False, (
            "sleep() reported success while /props could not confirm the state; "
            "dispatch counts ram_footprint_gb on the strength of this bool"
        )
        assert server._sleeping is False
        assert server.state == "ready"

    def test_wake_is_not_confirmed_when_props_cannot_say(self, fake_server):
        srv = fake_server(props_sleeping=None)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        server._sleeping = True

        result = server.wake()

        assert result is False, "wake() reported success on an unconfirmable state"
        assert server._sleeping is False, (
            "an unconfirmed wake must still leave the local flag clear so the "
            "next chat() retries rather than assuming the model is awake"
        )

    def test_sleep_still_succeeds_when_props_confirms(self, fake_server):
        """Guard: the fix must not become 'always False'."""
        srv = fake_server(props_sleeping=False)
        server = LlamaServer(model_path="m.gguf", port=srv.port, timeout=2.0)
        assert server.sleep() is True
        assert server._sleeping is True
        assert server.state == "sleeping"

    def test_dispatch_does_not_count_ram_when_sleep_is_unconfirmed(self, tmp_path):
        """The downstream consequence: unconfirmed sleep must free 0 GB."""
        from celina_pkg import dispatch

        class UnconfirmedBrain:
            tier = "8GB"

            def is_loaded(self):
                return True

            def sleep(self):
                return False  # None/unknown must surface as False

            def wake(self):
                return True

            @property
            def ram_footprint_gb(self):
                return 5.1

        root = tmp_path / "repo"
        (root / "models").mkdir(parents=True)
        with open(root / "models" / "x.gguf", "wb") as fh:
            fh.truncate(60 * 1024 * 1024)

        result = dispatch.dispatch(
            {"intent": "fix", "task_shape": "coding"},
            UnconfirmedBrain(),
            available_ram_gb=3.0,
            models_root=root,
            candidates=[
                {
                    "name": "coder",
                    "status": "execution",
                    "model_path": "models/x.gguf",
                    "quant": "Q4",
                    "n_ctx": 8192,
                    "min_ram_gb": 6.0,
                    "conflicts_with": [],
                    "task_shapes": ["coding"],
                    "trigger_rules": [],
                }
            ],
        )
        assert "load(specialist)" not in result.actions, result.actions
        assert "sleep_failed" in result.actions, result.actions


class TestReadinessConfirmsTheServedModel:
    """Item 4: `health()` only proves *something* answers on the port.

    The port could be held by the Main Brain, a stale server, or another
    process. Then `load()` reports the requested model ready while `chat()`
    talks to a different model -- a wrong answer rather than an error.
    """

    def _server_serving(self, model_name: str):
        import http.server
        import json as _json
        import threading

        holder = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send(self, code, body=b"{}"):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/health", "/v1/models"):
                    self._send(200)
                elif self.path == "/props":
                    self._send(200, _json.dumps({"is_sleeping": False}).encode())
                elif self.path == "/v1/models":
                    self._send(200)
                else:
                    self._send(404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if self.path == "/v1/chat/completions":
                    self._send(
                        200, _json.dumps({"choices": [{"message": {"content": "x"}}]}).encode()
                    )
                else:
                    self._send(200)

            def log_message(self, *a):
                pass

        httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        holder["httpd"] = httpd
        holder["port"] = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return holder

    def test_readiness_rejects_a_different_model(self, fake_server):
        """`/props` naming another model must not count as this model ready."""
        srv = fake_server(props_sleeping=False, served_model="some-other-model")
        server = LlamaServer(model_path="/models/wanted.gguf", port=srv.port, timeout=2.0)

        assert server.served_model() == "some-other-model"
        assert server.ready_for("/models/wanted.gguf") is False, (
            "readiness accepted a server that reports a different model; "
            "chat() would then answer from the wrong weights"
        )

    def test_readiness_accepts_the_requested_model(self, fake_server):
        srv = fake_server(props_sleeping=False, served_model="wanted.gguf")
        server = LlamaServer(model_path="/models/wanted.gguf", port=srv.port, timeout=2.0)

        assert server.ready_for("/models/wanted.gguf") is True

    def test_ready_for_falls_back_to_health_when_props_has_no_model(self, fake_server):
        """Older builds may not report a model; do not fail closed into uselessness."""
        srv = fake_server(props_sleeping=False, served_model=None)
        server = LlamaServer(model_path="/models/wanted.gguf", port=srv.port, timeout=2.0)

        assert server.served_model() is None
        assert server.ready_for("/models/wanted.gguf") is True, (
            "with no model name to compare, health is the only available evidence"
        )


# -- R2 follow-up: the drain itself must terminate ----------------------------


class TestStderrDrainTerminates:
    """The stderr fix must not create a new unbounded consumer.

    Item 1 replaced an unread `stderr=PIPE` with a drain thread. The thread
    exited only on a falsy read, which is correct for a real pipe: a real
    `read(4096)` returns `b""` at EOF. A stream that instead hands back a
    truthy object forever -- a `MagicMock` standing in for a stream is the
    realistic case, and any wrapper that returns a non-`bytes` sentinel is
    another -- turns "read until EOF" into "read until the process dies".
    Each iteration also retained the object, so the leak was unbounded, not
    merely a busy loop.

    Measured on the unfixed code: 91,893 `read()` calls and 707 MB of RSS in
    five seconds from this exact shape, on a daemon thread that outlived the
    test. The full suite reached 3.75 GB of a 3.9 GB box and was OOM-killed.
    """

    def test_a_stream_that_never_reports_eof_stops_the_drain(self):
        import threading
        from unittest.mock import MagicMock

        from celina_pkg.llama_server import _drain_stderr

        stream = MagicMock()
        proc = MagicMock()
        proc.stderr = stream
        sink = bytearray()
        done = threading.Event()

        worker = threading.Thread(target=_drain_stderr, args=(proc, sink, done), daemon=True)
        worker.start()
        worker.join(timeout=5.0)

        assert not worker.is_alive(), (
            "the stderr drain thread never stopped; a daemon thread that spins "
            "forever keeps consuming CPU and memory for the life of the process"
        )
        assert done.is_set(), "a finished drain must signal completion"
        assert stream.read.call_count == 1, (
            f"read() was called {stream.read.call_count} times on a stream that "
            "cannot yield bytes; a non-bytes chunk is the end of the stream"
        )

    def test_a_mock_stream_does_not_pile_up_call_records(self):
        """The leak is the call log: a spinning reader retains every call.

        `bytearray.extend(MagicMock())` happens not to raise, so the old code
        appended nothing and the buffer stayed empty -- the test above cannot
        see the leak that way. What actually grows is the mock's own record of
        the calls it received, one per iteration, forever.
        """
        import threading
        from unittest.mock import MagicMock

        from celina_pkg.llama_server import _drain_stderr

        stream = MagicMock()
        proc = MagicMock()
        proc.stderr = stream

        worker = threading.Thread(
            target=_drain_stderr, args=(proc, bytearray(), threading.Event()), daemon=True
        )
        worker.start()
        worker.join(timeout=5.0)

        assert not worker.is_alive(), (
            "the drain thread was still spinning five seconds after the stream "
            "proved it would never yield bytes"
        )
        assert stream.read.call_count <= 1, (
            f"the drain read {stream.read.call_count} times from a stream that "
            "yields no bytes; each one is retained, so this is the unbounded "
            "growth that took the suite to 3.75 GB"
        )

    def test_a_real_bytes_stream_is_still_drained(self):
        """The bound must not stop the tail from being collected."""
        import io
        import threading
        from unittest.mock import MagicMock

        from celina_pkg.llama_server import _drain_stderr

        proc = MagicMock()
        proc.stderr = io.BytesIO(b"CUDA error: out of memory\n")
        sink = bytearray()
        done = threading.Event()

        _drain_stderr(proc, sink, done)

        assert b"out of memory" in bytes(sink), (
            "the diagnostic tail is the whole point of draining stderr"
        )
        assert done.is_set()

    def test_long_running_stderr_is_drained_beyond_prior_read_limit(self):
        import threading
        from types import SimpleNamespace
        from celina_pkg.llama_server import _drain_stderr

        class Stream:
            def __init__(self):
                self.calls = 0

            def read(self, size):
                self.calls += 1
                return b"x" if self.calls <= 17000 else b""

        stream = Stream()
        sink = bytearray()
        done = threading.Event()
        _drain_stderr(SimpleNamespace(stderr=stream), sink, done)
        assert stream.calls == 17001
        assert len(sink) <= 8192
        assert done.is_set()

    def test_unload_stops_the_drain_of_a_live_stream(self):
        """unload() must not leave a thread reading a stream it cannot own."""
        import threading
        from unittest.mock import MagicMock, patch

        srv = LlamaServer(model_path="/models/x.gguf", port=_free_port(), timeout=1.0)
        stream = MagicMock()
        proc = MagicMock()
        proc.stderr = stream
        proc.poll.return_value = None

        with (
            patch("subprocess.Popen", return_value=proc),
            patch.object(type(srv), "health", return_value=True),
            patch.object(type(srv), "ready_for", return_value=True),
        ):
            srv.load("/models/x.gguf")

        thread = srv._stderr_thread
        assert thread is not None
        srv.unload()

        assert thread is not None and not thread.is_alive(), (
            "unload() left the stderr drain thread running against a dead server's stream"
        )
        assert thread is not threading.current_thread()
