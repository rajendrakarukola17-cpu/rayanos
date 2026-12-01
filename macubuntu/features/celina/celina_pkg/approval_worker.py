"""Worker-to-broker protocol prototype, NOT a process security boundary.

A trusted launcher must create and protect distinct worker/UI channels, derive
principal identity, and confine the worker away from every direct actuator.
This module is not wired into production. Same-UID checks or random handles
alone do not establish peer identity; never accept caller-selected sockets as
trusted deployment channels.
"""

from __future__ import annotations

import json
import os
import select
import socket
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

from .approval_broker import ApprovalBroker, ApprovalProtocolError, _snapshot
from .approval_coordinator import ApprovalCoordinator
from .approval_transport import (
    BrokerUIChannel,
    _hex64,
    _require_timeout,
    read_message,
    send_message,
)


class WorkerApprovalServer:
    """One trusted host's single-flight worker session, with no approval endpoint.

    Each request contains exactly kind, request_id, tool and arguments. The
    broker creates its own separate UI card and grant; the worker cannot submit
    UI decisions, grant handles or a principal. The supplied principal and
    sockets must come from a genuinely trusted launcher, which does not exist
    here. Worker liveness checks are on-demand and cannot prove provenance or
    undo an action already entered. A duplicated peer descriptor can keep the
    connection alive after the original peer exits.
    """

    def __init__(
        self,
        broker: ApprovalBroker,
        worker_sock: socket.socket,
        ui_sock: socket.socket,
        *,
        principal: str,
    ) -> None:
        if type(broker) is not ApprovalBroker:
            raise ValueError("trusted broker required")
        _require_timeout(worker_sock)
        if (
            worker_sock.family != socket.AF_UNIX
            or worker_sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM
        ):
            raise ApprovalProtocolError("worker channel must be a connected Unix stream")
        try:
            worker_sock.getpeername()
            a, b = os.fstat(worker_sock.fileno()), os.fstat(ui_sock.fileno())
            if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino):
                raise ApprovalProtocolError("worker and UI channels must be distinct")
        except OSError as exc:
            raise ApprovalProtocolError("worker channel unavailable") from exc
        self._worker = worker_sock
        self._closed = False
        self._state_lock = threading.Lock()
        self._serving = False
        self._seen: set[str] = set()
        self._ui = BrokerUIChannel(ui_sock, auxiliary_alive=self._worker_live)
        self._coordinator = ApprovalCoordinator(broker, self._ui, principal=principal)

    def _worker_live(self) -> bool:
        """A nonblocking Linux liveness/one-flight probe, not authentication."""
        if self._closed:
            return False
        try:
            rdhup = getattr(select, "POLLRDHUP", None)
            if type(rdhup) is not int:
                return False
            fd = self._worker.fileno()
            if fd < 0:
                return False
            watcher = select.poll()
            # Additional worker data during review is disallowed (no pipelining).
            watcher.register(fd, select.POLLIN | rdhup | select.POLLHUP | select.POLLERR)
            return not watcher.poll(0) and not self._closed and self._worker.fileno() == fd
        except Exception:
            return False

    def close(self) -> None:
        """Cancel pending review and close both inherited endpoints."""
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
        self._ui.close()
        try:
            self._worker.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._worker.close()

    @staticmethod
    def _response(request_id: str, outcome: Any) -> dict[str, Any]:
        if not outcome.dispatched:
            return {"kind": "result", "request_id": request_id, "status": "not_dispatched"}
        # A returned adapter value must be bounded JSON. Unsupported/large
        # results do not imply the adapter or its external effect failed.
        try:
            value = _snapshot(outcome.value)
            encoded = json.dumps(
                value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            ).encode("ascii")
            if len(encoded) > 30000:
                raise ApprovalProtocolError("result too large")
        except (ApprovalProtocolError, TypeError, ValueError, UnicodeError):
            return {"kind": "result", "request_id": request_id, "status": "returned_without_value"}
        return {"kind": "result", "request_id": request_id, "status": "returned", "value": value}

    def serve(self) -> None:
        """Run in the trusted broker host; deny malformed, replayed or parallel input."""
        with self._state_lock:
            if self._closed or self._serving:
                return
            self._serving = True
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="celina-approval") as pool:
                while not self._closed:
                    message = read_message(self._worker)
                    if (
                        set(message) != {"kind", "request_id", "tool", "arguments"}
                        or message["kind"] != "execute"
                        or not _hex64(message["request_id"])
                        or type(message["tool"]) is not str
                        or type(message["arguments"]) is not dict
                        or message["request_id"] in self._seen
                        or len(self._seen) >= 128
                    ):
                        break
                    request_id = message["request_id"]
                    self._seen.add(request_id)
                    future = pool.submit(
                        self._coordinator.review_and_execute, message["tool"], message["arguments"]
                    )
                    while not future.done():
                        if not self._worker_live():
                            self.close()
                            break
                        wait((future,), timeout=0.05)
                    if self._closed or not self._worker_live():
                        break
                    try:
                        response = self._response(request_id, future.result())
                    except Exception:
                        # Validation and adapter exceptions can have the same
                        # type. The adapter may have caused effects already.
                        response = {
                            "kind": "result",
                            "request_id": request_id,
                            "status": "outcome_unknown",
                        }
                    send_message(self._worker, response)
        except (ApprovalProtocolError, OSError, ValueError):
            pass
        finally:
            self.close()
