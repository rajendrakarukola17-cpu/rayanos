"""Managed llama-server subprocess + OpenAI-compatible HTTP client."""

from __future__ import annotations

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

# Ports this process has already handed out, so `free_port()` never returns
# the same number twice. Small and never cleared: the set only grows by one
# int per server started, and forgetting an entry is what causes the repeat.
_ISSUED_PORTS: set[int] = set()
_ISSUED_PORTS_LOCK = threading.Lock()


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
            "--port",
            str(self.port),
            "--sleep-idle-seconds",
            str(self.sleep_idle_seconds),
            "--models-memory-margin",
            str(self.models_memory_margin),
        ]
        return cmd

    def load(self, model_path: str | Path, *, ready_timeout: float | None = None) -> None:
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
        self.unload()
        self.model_path = str(model_path)
        cmd = self.build_command(self.model_path)
        # stderr is captured rather than discarded: it is the only place
        # llama-server explains why it refused to start.
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self._sleeping = False

        timeout = float(ready_timeout if ready_timeout is not None else self.timeout)
        deadline = time.monotonic() + timeout
        # Poll rather than sleep-then-check: a model that loads in 200ms should
        # not pay a fixed one-second penalty, and the interval is what makes
        # this cheap enough to call on every dispatch.
        interval = 0.05
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(self._startup_failure_detail())
            if self.health():
                return
            time.sleep(interval)
            interval = min(interval * 2, 0.5)

        # Still alive but never answered. Kill it before raising so the port is
        # released and the partial load does not stay resident.
        detail = self._startup_failure_detail()
        self.unload()
        raise TimeoutError(f"llama-server did not become ready within {timeout:.0f}s ({detail})")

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
        if proc is not None and proc.stderr is not None:
            try:
                tail = proc.stderr.read() or b""
                text = tail.decode("utf-8", "replace").strip()
            except (OSError, ValueError):
                text = ""
            if text:
                # Last few lines only: this ends up in an exception message.
                lines = [ln for ln in text.splitlines() if ln.strip()][-5:]
                parts.append("stderr: " + " | ".join(lines))
        parts.append(f"command: {' '.join(self.build_command())}")
        return "; ".join(parts)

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
            return False
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            _LOG.debug("sleep request to %s failed: %s", self.base_url, exc)
            # Not asleep: the request never landed. Leaving `_sleeping` False
            # means the next chat() will try wake(), which is the correct move
            # when we do not know the server's state.
            self._sleeping = False
            return False

        if not accepted:
            self._sleeping = False
            return False

        # A 2xx means the request was accepted, not that the weights left RAM.
        # Ask the server what state it is actually in (RY-07). If it cannot say,
        # fall back to the accepted response rather than inventing a failure --
        # older builds may not expose is_sleeping in /props at all.
        observed = self.is_asleep()
        if observed is None:
            self._sleeping = True
            return True
        self._sleeping = observed
        if not observed:
            _LOG.warning(
                "POST %s/sleep was accepted but /props still reports is_sleeping=false",
                self.base_url,
            )
        return observed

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
                    # server cannot say, so the accepted POST is the best
                    # evidence available; `False` means it is still asleep.
                    observed = self.is_asleep()
                    if observed is None:
                        self._sleeping = False
                        return True
                    if observed is False:
                        self._sleeping = False
                        return True
                    _LOG.warning(
                        "POST %s/wake was accepted but /props still reports is_sleeping=true",
                        self.base_url,
                    )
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
                return False
            self._sleeping = False
            return True

        # No in-process fallback was attempted, so we cannot claim success.
        return False

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """Call OpenAI-compatible /v1/chat/completions endpoint."""
        # `_sleeping` only records sleeps *we* asked for. `--sleep-idle-seconds`
        # lets the server evict itself with nobody telling us, and a request to
        # an idle-slept server is the failure upstream #29689 reports. Ask the
        # server what state it is in rather than trusting the local flag; a
        # None answer (older build, no /props) falls back to that flag.
        if self._sleeping or self.is_asleep():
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
