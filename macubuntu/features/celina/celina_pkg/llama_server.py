"""Managed llama-server subprocess + OpenAI-compatible HTTP client."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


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
        self.base_url = f"http://127.0.0.1:{self.port}"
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
        self._sleeping = False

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
        self._sleeping = False

    def health(self) -> bool:
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 3.0)) as resp:
                return int(getattr(resp, "status", 0)) == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def sleep(self) -> bool:
        """Put llama-server into sleep mode (or mark sleeping if endpoint unavailable)."""
        req = urllib.request.Request(
            f"{self.base_url}/sleep",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                self._sleeping = int(getattr(resp, "status", 0)) in (200, 204)
                return self._sleeping
        except (urllib.error.URLError, TimeoutError, OSError):
            self._sleeping = True
            return True

    def wake(self) -> bool:
        """Wake llama-server from sleep mode."""
        t0 = time.monotonic()
        req = urllib.request.Request(
            f"{self.base_url}/wake",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if int(getattr(resp, "status", 0)) in (200, 204):
                    self._sleeping = False
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        if self.model_path and (time.monotonic() - t0) < 2.5 and self._proc is None:
            self.load(self.model_path)
        self._sleeping = False
        return True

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
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
