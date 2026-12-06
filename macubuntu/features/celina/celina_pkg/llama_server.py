"""Managed llama-server subprocess + OpenAI-compatible HTTP client."""

from __future__ import annotations

import atexit
import functools
import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)
_LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"
_LFS_OID_PREFIX = "oid sha256:"


def model_candidates(model_path: str, root: Path | None = None) -> list[Path]:
    """Find an absolute, configured or checkout-relative model path."""
    path = Path(model_path).expanduser()
    if path.is_absolute():
        return [path]
    if root is not None:
        # Normalize symlinked, trailing-slash, and relative roots once. The
        # caller may be running outside the checkout, so do not use the
        # module's checkout root when an explicit root was supplied.
        return [Path(root).expanduser().resolve() / path]
    checkout = Path(__file__).resolve().parents[4]
    candidates = [checkout / path, path]
    configured = os.environ.get("CELINA_MODELS_DIR")
    if configured and path.parts[:1] == ("models",):
        candidates.insert(0, Path(configured).expanduser().resolve().joinpath(*path.parts[1:]))
    return candidates


def is_lfs_pointer(path: Path) -> bool:
    """Identify a valid Git LFS pointer without reading a model-sized file.

    Checking only the first magic bytes rejects a legitimate model that happens
    to begin with the same text. A pointer must also contain a valid SHA-256
    object line and a positive decimal size. CRLF line endings and additional
    Git LFS fields are accepted.
    """
    try:
        raw = path.read_bytes()[:4096]
    except OSError:
        return False
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return False
    if not lines or lines[0] != _LFS_POINTER.decode("ascii"):
        return False
    oid = next((line for line in lines[1:] if line.startswith(_LFS_OID_PREFIX)), None)
    size = next((line for line in lines[1:] if line.startswith("size ")), None)
    if oid is None or size is None:
        return False
    digest = oid[len(_LFS_OID_PREFIX) :]
    size_text = size[5:].strip()
    return len(digest) == 64 and all(c in "0123456789abcdefABCDEF" for c in digest) and size_text.isdigit() and int(size_text) >= 0


# Ports this process has already handed out, so `free_port()` never returns
# the same number twice. Small and never cleared: the set only grows by one
# int per server started, and forgetting an entry is what causes the repeat.
_ISSUED_PORTS: set[int] = set()
_ISSUED_PORTS_LOCK = threading.Lock()

# How much of a child's stderr is kept for diagnostics. A pipe holds ~64 KB;
# anything beyond that used to block the child inside write(2). The tail is
# what matters for an error message, so the buffer is bounded and old bytes are
# dropped rather than allowed to grow without limit.
_STDERR_TAIL_LIMIT = 8 * 1024


STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_READY = "ready"
STATE_SLEEPING = "sleeping"
STATE_FAILED = "failed"


def _same_model(a: str, b: str) -> bool:
    """Do two model identifiers name the same file?

    Compares basenames case-insensitively and also accepts a full-path suffix
    match, because llama-server reports whatever path it was started with while
    callers may hold either an absolute or a relative form.
    """
    na = os.path.basename(a.replace("\\", "/")).lower()
    nb = os.path.basename(b.replace("\\", "/")).lower()
    if na and na == nb:
        return True
    pa = a.replace("\\", "/").lower()
    pb = b.replace("\\", "/").lower()
    return pa.endswith("/" + pb) or pb.endswith("/" + pa)


def _drain_stderr(proc: subprocess.Popen[bytes], sink: bytearray, done: threading.Event) -> None:
    """Read a child's stderr continuously into a bounded tail buffer.

    Exists because `stderr=PIPE` without a reader is a deadlock: once the child
    writes past the pipe capacity it blocks in `write(2)` forever, stops making
    progress, and never becomes healthy -- which surfaces as a misleading
    startup timeout naming nothing.

    Reads in fixed chunks until EOF, keeping only the last `_STDERR_TAIL_LIMIT`
    bytes. Runs on a daemon thread so a child that never closes its stderr
    cannot keep the process alive. Never raises into the caller: a diagnostic
    helper must not be the reason a load fails.
    """
    stream = proc.stderr
    if stream is None:
        done.set()
        return
    try:
        while True:
            if done.is_set():
                # The owner asked us to stop (server reaped or recycled).
                # Without this a stream that never returns EOF -- a genuinely
                # stuck child, or a test double whose `read()` hands back a
                # fresh truthy object forever -- keeps this thread consuming
                # CPU and piling up whatever the object retains.
                break
            chunk = stream.read(4096)
            if not chunk:
                break
            if not isinstance(chunk, (bytes, bytearray)):
                # A read() that yields something other than bytes cannot be
                # drained meaningfully. Appending it would either raise or
                # -- for a Mock, which is what a test double is -- retain an
                # unbounded log of every call. Treat it as end of stream.
                break
            sink.extend(chunk)
            if len(sink) > _STDERR_TAIL_LIMIT:
                # Drop from the front; keep the most recent bytes.
                del sink[: len(sink) - _STDERR_TAIL_LIMIT]
    except (OSError, ValueError):
        pass
    finally:
        done.set()


def free_port(host: str = "127.0.0.1") -> int:
    """Return a port that nothing is listening on right now.

    The Main Brain owns 8080 for the life of the process, so a specialist
    started on the default port cannot bind: the second `llama-server` fails,
    and if the bind were to succeed the specialist's `chat()` (which builds its
    URL from `self.base_url`) would talk to whichever model owned the port. The
    two lifecycles are independent by design -- the Main Brain stays resident
    and sleeps between requests while specialists load and unload per task --
    so they cannot share one port.

    Asks the kernel for an unused port by binding port 0 and reading back the
    assignment, then retries while the answer repeats one this process has
    already handed out. Without the retry the kernel is free to return the same
    port again the moment the probe socket closes -- measured at 1 repeat in 40
    calls on an idle machine, which is far too high for a per-request code path.

    There is still a race between closing the socket and llama-server binding
    it (the classic bind-then-close limitation). It is narrow, and the
    alternative -- a process-global counter -- is worse because it can hand out
    a port the OS or another process already owns. A collision surfaces as
    llama-server failing to start, which `load()` now reports with the exit code
    and stderr rather than silently returning.
    """
    for _ in range(64):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, 0))
            port = int(sock.getsockname()[1])
        with _ISSUED_PORTS_LOCK:
            if port not in _ISSUED_PORTS:
                _ISSUED_PORTS.add(port)
                return port
        # The kernel just handed back a port this process is already using.
        # Bounded so a pathological host cannot spin here forever.
    raise RuntimeError("could not find an unused port after 64 attempts")


def detect_ram_tier() -> str:
    """Return '8GB' | '16GB' | '32GB' using psutil.virtual_memory().total (with /proc/meminfo fallback)."""
    total_bytes = 0
    try:
        import psutil  # type: ignore[import-untyped]

        total_bytes = int(psutil.virtual_memory().total)
    except Exception:
        try:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        total_bytes = kb * 1024
                        break
        except OSError:
            total_bytes = 8 * 1024**3

    gb = total_bytes / (1024**3)
    if gb >= 24.0:
        return "32GB"
    if gb >= 12.0:
        return "16GB"
    return "8GB"


def _serialized(fn: Any) -> Any:
    @functools.wraps(fn)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return fn(self, *args, **kwargs)

    return wrapper


class LlamaServer:
    """Managed llama-server subprocess with sleep-mode hot-switching support."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        ctx: int = 4096,
        port: int = 8080,
        sleep_idle_seconds: int = 60,
        models_memory_margin: int = 256,
        binary: str | None = None,
        timeout: float = 120.0,
        ready_timeout_s: float | None = None,
    ) -> None:
        self.model_path = str(model_path) if model_path else ""
        self.ctx = int(ctx)
        self.port = int(port)
        self.sleep_idle_seconds = int(sleep_idle_seconds)
        self.models_memory_margin = int(models_memory_margin)
        self.binary = binary or shutil.which("llama-server") or "/usr/local/bin/llama-server"
        self.timeout = float(timeout)
        self.ready_timeout_s = float(ready_timeout_s) if ready_timeout_s is not None else None
        # Hardcoded loopback + integer port, so the urlopen() calls below can
        # never be pointed at a file:// or custom-scheme URL.
        self.base_url = f"http://127.0.0.1:{self.port}"  # nosec B310 — loopback literal
        self._proc: subprocess.Popen[bytes] | None = None
        self._sleeping = False
        # Bounded tail of the current child's stderr, filled by a drain thread.
        self._stderr_tail = bytearray()
        self._stderr_drained = threading.Event()
        self._stderr_thread: threading.Thread | None = None
        # Lifecycle surface kept from the #121 implementation on main:
        # state/last_error for observability, _lock serialising chat.
        self.state: str = STATE_STOPPED
        self.last_error: str = ""
        self._lock = threading.RLock()

    @property
    def stderr_tail(self) -> str:
        """Decoded bounded stderr tail (main-side name for _stderr_tail)."""
        return bytes(self._stderr_tail).decode("utf-8", "replace")

    def build_command(self, model_path: str | None = None) -> list[str]:
        m = model_path or self.model_path
        cmd = [
            self.binary,
            "-m",
            m,
            "-c",
            str(self.ctx),
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--sleep-idle-seconds",
            str(self.sleep_idle_seconds),
            "--models-memory-margin",
            str(self.models_memory_margin),
        ]
        return cmd

    @_serialized
    def load(
        self,
        model_path: str | Path,
        *,
        ready_timeout: float | None = None,
        ready_timeout_s: float | None = None,
    ) -> bool:
        """Start llama-server and wait until it can actually answer.

        `Popen` returning is not the same as the server being usable: it still
        has to map the GGUF, allocate the KV cache and bind its port, which for
        a multi-GB model is seconds, not microseconds. Returning here let the
        caller's next `chat()` hit ECONNREFUSED immediately after a successful
        `load()`, which reads as a transport fault rather than a slow start
        (RY-02).

        Raises:
            RuntimeError: the process exited during startup. The captured
                stderr tail is included -- it used to go to DEVNULL, so a bad
                GGUF or a missing shared library produced no diagnostic at all.
            TimeoutError: it stayed alive but never became reachable within
                `ready_timeout` (default: `self.timeout`).

        On either failure the process is terminated: a half-started server left
        running would hold a port and a fraction of the model in RAM, which is
        worse than not starting it.
        """
        if self.unload() is not True:
            self.state = STATE_FAILED
            raise RuntimeError("previous server cleanup was not confirmed")
        self.state = STATE_STARTING
        if self._port_in_use():
            self.state = STATE_FAILED
            self.last_error = f"port {self.port} already in use"
            raise RuntimeError(self.last_error)
        self.model_path = str(model_path)
        cmd = self.build_command(self.model_path)
        # stderr is captured rather than discarded: it is the only place
        # llama-server explains why it refused to start.
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            self.state = STATE_FAILED
            self.last_error = f"could not start llama-server for {self.model_path!r}: {exc}"
            raise
        self._sleeping = False
        # Drain immediately, before any waiting. Nothing else reads this pipe,
        # and the child blocks the moment it fills.
        self._stderr_tail = bytearray()
        self._stderr_drained = threading.Event()
        self._stderr_thread = threading.Thread(
            target=_drain_stderr,
            args=(self._proc, self._stderr_tail, self._stderr_drained),
            name=f"llama-stderr-{self.port}",
            daemon=True,
        )
        self._stderr_thread.start()

        if ready_timeout is None:
            ready_timeout = ready_timeout_s if ready_timeout_s is not None else self.ready_timeout_s
        timeout = float(ready_timeout if ready_timeout is not None else self.timeout)
        deadline = time.monotonic() + timeout
        # Poll rather than sleep-then-check: a model that loads in 200ms should
        # not pay a fixed one-second penalty, and the interval is what makes
        # this cheap enough to call on every dispatch.
        interval = 0.05
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                if self._stderr_thread is not None:
                    self._stderr_thread.join(timeout=0.2)
                self.state = STATE_FAILED
                self.last_error = self._startup_failure_detail()
                self.unload()
                self.state = STATE_FAILED
                raise RuntimeError(self.last_error)
            served = self.served_model()
            if served is not None and not _same_model(served, str(model_path)):
                self.state = STATE_FAILED
                self.last_error = f"wrong model served: {served!r} (wanted {model_path})"
                self.unload()
                self.state = STATE_FAILED
                raise RuntimeError(self.last_error)
            if self.ready_for(self.model_path) and self._proc.poll() is None:
                self.state = STATE_READY
                atexit.register(self.unload)
                return True
            time.sleep(interval)
            interval = min(interval * 2, 0.5)

        # Still alive but never answered. Kill it before raising so the port is
        # released and the partial load does not stay resident.
        detail = self._startup_failure_detail()
        self.unload()
        self.state = STATE_FAILED
        self.last_error = f"llama-server did not become ready within {timeout:.0f}s ({detail})"
        raise TimeoutError(self.last_error)

    def _startup_failure_detail(self) -> str:
        """Best-effort description of why a just-started server is not usable.

        Never raises: this runs on failure paths, and a diagnostic helper that
        can itself throw would mask the error it is describing.
        """
        parts = []
        proc = self._proc
        if proc is not None and proc.poll() is not None:
            parts.append(f"llama-server exited with code {proc.returncode}")
        else:
            parts.append("llama-server is running but not answering")
        # Read the buffer the drain thread fills. This must never touch
        # `proc.stderr` directly: `read()` blocks until EOF, and on a process
        # that is alive but never healthy that is forever -- it made the
        # `ready_timeout` contract unenforceable (item 2).
        text = bytes(self._stderr_tail).decode("utf-8", "replace").strip()
        if text:
            # Last few lines only: this ends up in an exception message.
            lines = [ln for ln in text.splitlines() if ln.strip()][-5:]
            parts.append("stderr: " + " | ".join(lines))
        parts.append(f"command: {' '.join(self.build_command())}")
        return "; ".join(parts)

    @_serialized
    def unload(self) -> bool:
        """Terminate the managed llama-server subprocess if running."""
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=2.0)
            self._proc = None
        self._sleeping = False
        # Tell the drain thread its stream is about to become meaningless.
        # A real child's stderr hits EOF when the process dies, but a stream
        # that never reports EOF would otherwise keep that daemon thread
        # looping for the rest of the process's life.
        self._stderr_drained.set()
        thread = self._stderr_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._stderr_thread = None
        self.state = STATE_STOPPED
        atexit.unregister(self.unload)
        return True

    def running(self) -> bool:
        """Whether this instance owns a live server process."""
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start_ready(self, model_path: str | Path) -> None:
        """Start the owned server and require confirmed readiness."""
        if self.load(model_path) is not True:
            raise RuntimeError(self.last_error or "llama-server failed to start")

    def _port_in_use(self) -> bool:
        """Main-side compat: True if something already listens on self.port."""
        import socket as _socket

        try:
            with _socket.create_connection(("127.0.0.1", self.port), timeout=0.25):
                return True
        except OSError:
            return False

    def _read_stderr_tail(self, max_bytes: int = 2048) -> str:
        """Main-side compat: decoded stderr tail, capped at max_bytes."""
        return self.stderr_tail[-max_bytes:]

    def _verify_served_model(self) -> bool:
        """Main-side compat: server is up and serving self.model_path."""
        return self.ready_for(self.model_path)

    def health(self) -> bool:
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 3.0)) as resp:  # nosec B310 — base_url is the loopback literal above
                return int(getattr(resp, "status", 0)) == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def is_asleep(self) -> bool | None:
        """Ask the server whether it is sleeping, via `GET /props`.

        Returns None when the question cannot be answered -- server not running,
        timeout, or a `/props` payload with no `is_sleeping` field. The three
        answers are deliberately distinct: "awake" and "cannot tell" lead to
        different decisions, and collapsing them is how a lifecycle starts
        reporting state it invented.

        This is the same signal `llm/lifecycle_router.py:unload_model()` uses in
        its single-model fallback, which is why it is preferred over inventing a
        local flag: `is_sleeping` is the server's own account of itself.
        """
        try:
            with urllib.request.urlopen(  # nosec B310 — base_url is the loopback literal in __init__
                f"{self.base_url}/props", timeout=2.5
            ) as resp:
                if int(getattr(resp, "status", 0)) != 200:
                    return None
                payload = json.loads(resp.read() or b"{}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            _LOG.debug("could not read /props from %s: %s", self.base_url, exc)
            return None
        if not isinstance(payload, dict) or "is_sleeping" not in payload:
            # Supported by newer builds only. Absent is not "awake".
            return None
        return bool(payload["is_sleeping"])

    def served_model(self) -> str | None:
        """The model the server says it is serving, from `GET /props`.

        None when it does not say -- server down, no such field, or a build
        that omits it. Kept separate from `health()`, which only proves that
        *something* answers on the port.
        """
        payload = None
        try:
            with urllib.request.urlopen(  # nosec B310 — base_url is the loopback literal in __init__
                f"{self.base_url}/props", timeout=2.5
            ) as resp:
                if int(getattr(resp, "status", 0)) == 200:
                    payload = json.loads(resp.read() or b"{}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            _LOG.debug("could not read served model from %s: %s", self.base_url, exc)
        if not isinstance(payload, dict):
            payload = {}
        for key in ("model_path", "model", "model_alias"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
        # Fallback: builds/endpoints that omit /props still name the model
        # at /v1/models (the #121 implementation's source).
        try:
            with urllib.request.urlopen(  # nosec B310 — base_url is the loopback literal in __init__
                f"{self.base_url}/v1/models", timeout=2.5
            ) as resp:
                if int(getattr(resp, "status", 0)) != 200:
                    return None
                payload = json.loads(resp.read() or b"{}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            mid = data[0].get("id")
            if isinstance(mid, str) and mid:
                return mid
        return None

    def ready_for(self, model_path: str | Path) -> bool:
        """Is this server awake AND serving the model we asked for?

        `health()` alone is not enough. The port may be held by the Main Brain,
        a stale server, or anything else that answers `/health`; `load()` would
        then report the requested model ready while `chat()` talked to a
        different set of weights -- a wrong answer instead of an error.

        Falls back to `health()` when the server cannot name its model: an
        older build that omits the field must not become permanently unready.
        """
        if not self.health():
            return False
        served = self.served_model()
        if served is None:
            # No name to compare. Health is the only evidence available.
            return True
        return _same_model(served, str(model_path))

    @_serialized
    def sleep(self) -> bool:
        """Ask llama-server to evict its weights. True only if it confirmed.

        Previously this returned True on every failure path and set
        `_sleeping = True` regardless, so a sleep against a server that was not
        running reported success while freeing nothing. `MainBrain.sleep()`
        discarded the bool and marked itself unloaded on the strength of it,
        which is how dispatch came to believe memory had been reclaimed
        (`dispatch.py` frees the Main Brain specifically to make room).

        Failing closed here matters more than it looks: the caller's next step
        is either "load a specialist that now fits" or "load one that does
        not", and only the server can tell us which.
        """
        req = urllib.request.Request(
            f"{self.base_url}/sleep",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:  # nosec B310 — base_url is the loopback literal above
                accepted = int(getattr(resp, "status", 0)) in (200, 204)
        except urllib.error.HTTPError as exc:
            # 404/405 means the endpoint is not implemented on this build, which
            # is a different fact from "the model is asleep" (NEW-01). A 5xx is
            # the server declining. Neither is success.
            _LOG.info(
                "sleep endpoint %s/sleep returned HTTP %s; the running llama-server "
                "build may not implement POST /sleep",
                self.base_url,
                exc.code,
            )
            self._sleeping = False
            self.state = STATE_READY
            return False
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            _LOG.debug("sleep request to %s failed: %s", self.base_url, exc)
            # Not asleep: the request never landed. Leaving `_sleeping` False
            # means the next chat() will try wake(), which is the correct move
            # when we do not know the server's state.
            self._sleeping = False
            self.state = STATE_READY if self.running() else STATE_FAILED
            return False

        if not accepted:
            self._sleeping = False
            self.state = STATE_READY
            return False

        # A 2xx means the request was accepted, not that the weights left RAM.
        # Ask the server what state it is actually in (RY-07). If it cannot
        # say, that is NOT confirmation: dispatch counts `ram_footprint_gb` on
        # the strength of this bool, so "unknown" must not be spent as "freed".
        # Falling back to the accepted POST here would repeat RY-01's mistake in
        # a quieter form.
        observed = self.is_asleep()
        if observed is None:
            _LOG.warning(
                "POST %s/sleep was accepted but /props could not confirm the "
                "sleep state; treating the sleep as unconfirmed",
                self.base_url,
            )
            self._sleeping = False
            self.state = STATE_READY
            return False
        self._sleeping = observed
        if not observed:
            _LOG.warning(
                "POST %s/sleep was accepted but /props still reports is_sleeping=false",
                self.base_url,
            )
            self.state = STATE_READY
            return False
        self.state = STATE_SLEEPING
        return observed

    @_serialized
    def wake(self) -> bool:
        """Wake llama-server from sleep mode, starting it if it is not running.

        Returns True only when the server is actually reachable afterwards.
        Previously this returned True on every path: the ``/wake`` request was
        swallowed with ``except: pass``, and the fallback ``load()`` was called
        without a guard and its result discarded -- while its ``Popen`` sends
        stderr to DEVNULL, so a missing binary or a bad GGUF vanished entirely.
        ``chat()`` then issued a completion to a server that was never started
        and reported the connection error, blaming the wrong layer.
        """
        t0 = time.monotonic()
        req = urllib.request.Request(
            f"{self.base_url}/wake",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:  # nosec B310 — base_url is the loopback literal above
                if int(getattr(resp, "status", 0)) in (200, 204):
                    # Confirm rather than assume (RY-07). `None` means the
                    # server cannot say, which is not a confirmation: report
                    # it as such rather than guessing that the model is awake.
                    observed = self.is_asleep()
                    if observed is None:
                        _LOG.warning(
                            "POST %s/wake was accepted but /props could not "
                            "confirm the wake state; treating it as unconfirmed",
                            self.base_url,
                        )
                        self._sleeping = False
                        self.state = STATE_FAILED if not self.running() else STATE_SLEEPING
                        return False
                    if observed is False:
                        self._sleeping = False
                        self.state = STATE_READY
                        return True
                    _LOG.warning(
                        "POST %s/wake was accepted but /props still reports is_sleeping=true",
                        self.base_url,
                    )
                    self.state = STATE_SLEEPING
                    return False
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # Expected when the server is asleep or absent; the fallback below
            # decides the real outcome. Logged so "wake did nothing" is visible.
            _LOG.debug("wake request to %s failed: %s", self.base_url, exc)

        if self.model_path and (time.monotonic() - t0) < 2.5 and self._proc is None:
            try:
                self.load(self.model_path)
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                # Popen raises OSError (e.g. binary not on PATH); load() raises
                # ValueError for an unusable model path, RuntimeError when the
                # process exits during startup, and TimeoutError when it never
                # becomes reachable. None may escape here: wake() is a
                # bool-returning "make it ready" call, and `chat()` calls it
                # from inside a request.
                _LOG.warning(
                    "could not start llama-server for %r: %s (server binary: %r)",
                    self.model_path,
                    exc,
                    self.build_command(self.model_path)[0] if self.model_path else None,
                )
                self._sleeping = False
                self.state = STATE_FAILED
                return False
            self._sleeping = False
            self.state = STATE_READY
            return True

        # No in-process fallback was attempted, so we cannot claim success.
        self.state = STATE_SLEEPING if self._sleeping and self.running() else STATE_FAILED
        return False

    @_serialized
    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """Call OpenAI-compatible /v1/chat/completions endpoint."""
        # `_sleeping` only records sleeps *we* asked for. `--sleep-idle-seconds`
        # lets the server evict itself with nobody telling us, and a request to
        # an idle-slept server is the failure upstream #29689 reports. Ask the
        # server what state it is in rather than trusting the local flag; a
        # None answer (older build, no /props) falls back to that flag.
        if self._sleeping or self.is_asleep():
            if not self.wake():
                raise RuntimeError(self.last_error or "llama-server failed to wake")
        payload: dict[str, Any] = {
            "model": kwargs.pop("model", os.path.basename(self.model_path) or "local"),
            "messages": messages,
        }
        payload.update(kwargs)
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310 — base_url is the loopback literal above
            return dict(json.loads(resp.read().decode("utf-8")))
