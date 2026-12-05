"""Managed llama-server subprocess + OpenAI-compatible HTTP client."""

from __future__ import annotations

import atexit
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


def model_candidates(model_path: str, root: Path | None = None) -> list[Path]:
    """Find an absolute, configured or checkout-relative model path."""
    path = Path(model_path)
    if path.is_absolute():
        return [path]
    if root is not None:
        return [root / path]
    checkout = Path(__file__).resolve().parents[4]
    candidates = [checkout / path, path]
    configured = os.environ.get("CELINA_MODELS_DIR")
    if configured and path.parts[:1] == ("models",):
        candidates.insert(0, Path(configured).joinpath(*path.parts[1:]))
    return candidates


def is_lfs_pointer(path: Path) -> bool:
    """Identify a Git LFS pointer without reading the whole weights file."""
    with path.open("rb") as stream:
        return stream.read(len(_LFS_POINTER)) == _LFS_POINTER


STATE_STOPPED = "stopped"
STATE_STARTING = "starting"
STATE_READY = "ready"
STATE_SLEEPING = "sleeping"
STATE_UNLOADING = "unloading"
STATE_FAILED = "failed"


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


class LlamaServer:
    """Managed llama-server subprocess with explicit, lock-serialized lifecycle states."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        ctx: int = 4096,
        port: int = 8080,
        sleep_idle_seconds: int = 60,
        models_memory_margin: int = 256,
        binary: str | None = None,
        timeout: float = 120.0,
        ready_timeout_s: float = 10.0,
    ) -> None:
        self.model_path = str(model_path) if model_path else ""
        self.ctx = int(ctx)
        self.port = int(port)
        self.sleep_idle_seconds = int(sleep_idle_seconds)
        self.models_memory_margin = int(models_memory_margin)
        self.binary = binary or shutil.which("llama-server") or "/usr/local/bin/llama-server"
        self.timeout = float(timeout)
        self.ready_timeout_s = float(ready_timeout_s)
        # All HTTP requests go to the fixed loopback host, never a caller-supplied URL.
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._proc: subprocess.Popen[bytes] | None = None
        self._sleeping = False
        self.state: str = STATE_STOPPED
        self.last_error: str = ""
        self.stderr_tail: str = ""
        self._lock = threading.RLock()
        self._stderr_buffer = bytearray()
        self._stderr_lock = threading.Lock()
        self._stderr_thread: threading.Thread | None = None

    def build_command(self, model_path: str | None = None) -> list[str]:
        m = model_path or self.model_path
        return [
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

    def _port_in_use(self) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            return sock.connect_ex(("127.0.0.1", self.port)) == 0

    def _drain_stderr(self, stream: Any, buffer: bytearray) -> None:
        """Continuously drain the pipe while retaining only a bounded diagnostic tail."""
        try:
            while True:
                chunk = stream.read(4096)
                if not isinstance(chunk, bytes) or not chunk:
                    break
                with self._stderr_lock:
                    buffer.extend(chunk)
                    del buffer[:-2048]
        except (OSError, ValueError):
            pass
        finally:
            stream.close()

    def _read_stderr_tail(self) -> str:
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=0.2)
        with self._stderr_lock:
            return bytes(self._stderr_buffer).decode("utf-8", errors="replace")

    def _verify_served_model(self) -> bool:
        """Verify /models (if present) serves the requested model."""
        if not self.model_path:
            return True
        expected = os.path.basename(self.model_path)
        req = urllib.request.Request(f"{self.base_url}/v1/models", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:  # nosec B310
                if int(getattr(resp, "status", 0)) != 200:
                    return True
                data = json.loads(resp.read().decode("utf-8"))
                models = data.get("data") or []
                if not models:
                    return True
                ids = [str(m.get("id", "")) for m in models]
                return any(expected in mid or mid in expected for mid in ids)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return True
            return False
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return True

    def load(self, model_path: str | Path, *, ready_timeout_s: float | None = None) -> bool:
        """Start llama-server and wait for /health + model verification."""
        with self._lock:
            if not self.unload():
                return False
            self.model_path = str(model_path)
            self.last_error = ""
            self.stderr_tail = ""
            with self._stderr_lock:
                self._stderr_buffer = bytearray()

            if self._port_in_use():
                self.state = STATE_FAILED
                self.last_error = f"port {self.port} already in use by another process"
                _LOG.warning(self.last_error)
                return False

            self.state = STATE_STARTING
            cmd = self.build_command(self.model_path)
            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                self.state = STATE_FAILED
                self.last_error = f"could not start llama-server for {self.model_path!r}: {exc} (server binary: {self.binary!r})"
                _LOG.warning(self.last_error)
                self._proc = None
                return False

            if self._proc.stderr is not None:
                self._stderr_thread = threading.Thread(
                    target=self._drain_stderr,
                    args=(self._proc.stderr, self._stderr_buffer),
                    daemon=True,
                )
                self._stderr_thread.start()

            deadline = time.monotonic() + (
                float(ready_timeout_s) if ready_timeout_s is not None else self.ready_timeout_s
            )
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    self.stderr_tail = self._read_stderr_tail()
                    self.state = STATE_FAILED
                    self.last_error = (
                        f"llama-server exited during start (rc={self._proc.returncode})"
                    )
                    self._proc.wait()
                    self._proc = None
                    return False
                if self.health():
                    if not self._verify_served_model():
                        self.last_error = f"wrong model served on port {self.port}"
                        self.unload()
                        self.state = STATE_FAILED
                        return False
                    self._sleeping = False
                    self.state = STATE_READY
                    atexit.register(self.unload)
                    return True
                time.sleep(0.05)

            self.last_error = f"llama-server did not become healthy within {self.ready_timeout_s}s"
            self.unload()
            self.state = STATE_FAILED
            return False

    def unload(self) -> bool:
        """Terminate the managed llama-server subprocess and confirm exit."""
        with self._lock:
            self.state = STATE_UNLOADING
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
            self.state = STATE_STOPPED
            atexit.unregister(self.unload)
            return True

    def running(self) -> bool:
        """Whether this instance owns a live server process."""
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start_ready(self, model_path: str | Path) -> None:
        """Start the owned server and fail closed if it never becomes ready."""
        if not self.load(model_path):
            raise RuntimeError(self.last_error or "llama-server failed to start")

    def health(self) -> bool:
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 3.0)) as resp:  # nosec B310
                return int(getattr(resp, "status", 0)) == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def sleep(self) -> bool:
        """Put llama-server into sleep mode. Returns True only if verified."""
        with self._lock:
            req = urllib.request.Request(
                f"{self.base_url}/sleep",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=2.5) as resp:  # nosec B310
                    ok = int(getattr(resp, "status", 0)) in (200, 204)
                    self._sleeping = ok
                    if ok:
                        self.state = STATE_SLEEPING
                    return ok
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self._sleeping = False
                self.last_error = f"sleep failed: {exc}"
                return False

    def wake(self) -> bool:
        """Wake llama-server from sleep mode, starting it if not running."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                req = urllib.request.Request(
                    f"{self.base_url}/wake",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=2.5) as resp:  # nosec B310
                        if int(getattr(resp, "status", 0)) in (200, 204) and self.health():
                            self._sleeping = False
                            self.state = STATE_READY
                            return True
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    self.last_error = f"wake failed: {exc}"
                    self.state = STATE_FAILED
                    return False

            if not self.model_path:
                self.state = STATE_FAILED
                self.last_error = "cannot wake: no model_path configured"
                return False

            return self.load(self.model_path)

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """Call OpenAI-compatible /v1/chat/completions endpoint."""
        with self._lock:
            if self._sleeping:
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
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310
                return dict(json.loads(resp.read().decode("utf-8")))
