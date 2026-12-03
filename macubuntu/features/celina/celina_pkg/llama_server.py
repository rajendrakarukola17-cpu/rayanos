"""Managed llama-server subprocess + OpenAI-compatible HTTP client."""

from __future__ import annotations

import atexit
import json
import logging
import os
import shutil
import socket
import subprocess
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
    ) -> None:
        self.model_path = str(model_path) if model_path else ""
        self.ctx = int(ctx)
        self.port = int(port)
        self.sleep_idle_seconds = int(sleep_idle_seconds)
        self.models_memory_margin = int(models_memory_margin)
        self.binary = binary or shutil.which("llama-server") or "/usr/local/bin/llama-server"
        self.timeout = float(timeout)
        # Hardcoded loopback + integer port, so the urlopen() calls below can
        # never be pointed at a file:// or custom-scheme URL.
        self.base_url = f"http://127.0.0.1:{self.port}"  # nosec B310 — loopback literal
        self._proc: subprocess.Popen[bytes] | None = None
        self._sleeping = False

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

    def load(self, model_path: str | Path) -> None:
        """Start (or restart) llama-server with the given GGUF model_path."""
        self.unload()
        self.model_path = str(model_path)
        cmd = self.build_command(self.model_path)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        atexit.register(self.unload)
        self._sleeping = False

    def running(self) -> bool:
        """Whether this instance owns a live server process."""
        return self._proc is not None and self._proc.poll() is None

    def start_ready(self, model_path: str | Path) -> None:
        """Start our server and wait for its weights to be ready."""
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                raise RuntimeError(f"llama-server port {self.port} is already in use")
        except ConnectionRefusedError:
            pass

        self.load(model_path)
        deadline = time.monotonic() + self.timeout
        try:
            while self.running():
                if self.health() and self.running():
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError("llama-server did not finish loading")
                time.sleep(0.1)
            raise RuntimeError("llama-server exited before becoming ready")
        except Exception:
            self.unload()
            raise

    def unload(self) -> None:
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
            atexit.unregister(self.unload)
        self._sleeping = False

    def health(self) -> bool:
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 3.0)) as resp:  # nosec B310 — base_url is the loopback literal above
                return int(getattr(resp, "status", 0)) == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def sleep(self) -> bool:
        """Request sleep; return False if the server did not confirm it."""
        req = urllib.request.Request(
            f"{self.base_url}/sleep",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:  # nosec B310 — base_url is the loopback literal above
                self._sleeping = int(getattr(resp, "status", 0)) in (200, 204)
                return self._sleeping
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            _LOG.debug("sleep request to %s failed: %s", self.base_url, exc)
            return False

    def wake(self) -> bool:
        """Wake llama-server from sleep mode, starting it if it is not running.

        A running server confirms wake through its HTTP endpoint. A cold
        start waits for the health check within the server startup timeout.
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
                    self._sleeping = False
                    return True
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # Expected when the server is asleep or absent; the fallback below
            # decides the real outcome. Logged so "wake did nothing" is visible.
            _LOG.debug("wake request to %s failed: %s", self.base_url, exc)

        if self.model_path and (time.monotonic() - t0) < 2.5 and not self.running():
            try:
                self.start_ready(self.model_path)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                _LOG.warning(
                    "could not start llama-server for %r: %s (server binary: %r)",
                    self.model_path,
                    exc,
                    self.build_command(self.model_path)[0] if self.model_path else None,
                )
                self._sleeping = False
                return False
            self._sleeping = False
            return True

        # No in-process fallback was attempted, so we cannot claim success.
        return False

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """Call OpenAI-compatible /v1/chat/completions endpoint."""
        if self._sleeping:
            self.wake()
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
