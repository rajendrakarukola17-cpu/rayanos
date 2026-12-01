"""Review lifecycle prototype, not a trusted UI or an isolation boundary.

The host must provide an authenticated channel, a trusted scheduler and a
trusted view. These objects must not be exposed to untrusted workers. Callbacks
are protocol state, not evidence that a human saw or understood the contents.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .approval_transport import ReviewRequest, UIApprovalChannel


@dataclass(slots=True)
class _Review:
    request: ReviewRequest
    event: threading.Event = field(default_factory=threading.Event)
    end_reached: bool = False
    acknowledged: bool = False
    decision: bool = False


class ApprovalReviewService:
    """Connect a validated UI channel to a trusted, scheduled review view.

    The view's ``show`` receives the complete ReviewRequest and three callbacks:
    end-reached, acknowledge(bool), and choose(bool). It must call end-reached
    only after its own accessible view reports that the end is reachable and
    has been reached, and acknowledge only for a deliberate user control.
    A generic view can lie; this class alone does not establish human review.
    """

    def __init__(
        self,
        channel: UIApprovalChannel,
        schedule: Callable[[Callable], Any],
        view: Any,
        *,
        review_timeout: float = 60.0,
    ) -> None:
        if type(channel) is not UIApprovalChannel or not callable(schedule):
            raise ValueError("trusted UI channel and scheduler required")
        if not all(callable(getattr(view, name, None)) for name in ("show", "hide", "close")):
            raise ValueError("trusted review view required")
        if (
            type(review_timeout) not in (float, int)
            or not math.isfinite(review_timeout)
            or not 0 < review_timeout <= 300
        ):
            raise ValueError("invalid review timeout")
        self._channel = channel
        self._schedule = schedule
        self._view = view
        self._timeout = float(review_timeout)
        self._lock = threading.Lock()
        self._active: _Review | None = None
        self._closed = False
        self._serving = False

    def _current_locked(self, review: _Review) -> bool:
        return not self._closed and self._active is review and not review.event.is_set()

    def _end(self, review: _Review, value: bool) -> bool:
        if type(value) is not bool:
            return False
        with self._lock:
            if not self._current_locked(review):
                return False
            review.end_reached = value
            if not value:
                review.acknowledged = False
            return True

    def _ack(self, review: _Review, value: bool) -> bool:
        if type(value) is not bool:
            return False
        with self._lock:
            if not self._current_locked(review) or (value and not review.end_reached):
                return False
            review.acknowledged = value
            return True

    def _choose(self, review: _Review, decision: bool) -> bool:
        if type(decision) is not bool:
            return False
        with self._lock:
            if not self._current_locked(review):
                return False
            if decision and not (review.end_reached and review.acknowledged):
                return False
            review.decision = decision
            review.event.set()
            return True

    def _show(self, review: _Review) -> None:
        with self._lock:
            if not self._current_locked(review):
                return
        try:
            self._view.show(
                review.request,
                lambda value=True: self._end(review, value),
                lambda value: self._ack(review, value),
                lambda value: self._choose(review, value),
            )
        except Exception:
            self.close()

    def _hide(self, review: _Review) -> None:
        try:
            self._view.hide(review.request.card.request_id)
        except Exception:
            self.close()

    def close(self) -> None:
        """Cancel review, close the socket, and schedule view destruction."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            active = self._active
            self._active = None
            if active is not None:
                active.event.set()
        self._channel.close()
        try:
            self._schedule(self._view.close)
        except Exception:
            pass  # The channel is already closed; a dead scheduler cannot approve.

    def serve(self) -> None:
        """Run on a worker thread; GUI operations are passed to the scheduler."""
        with self._lock:
            if self._closed or self._serving:
                return
            self._serving = True
        try:
            while True:
                request = self._channel.receive()
                review = _Review(request)
                with self._lock:
                    if self._closed:
                        break
                    self._active = review
                self._schedule(lambda current=review: self._show(current))
                if not review.event.wait(self._timeout):
                    break
                with self._lock:
                    if self._closed or self._active is not review:
                        break
                    self._active = None
                    decision = review.decision
                if not self._channel.respond(
                    request.card.request_id, request.card.payload_hash, decision
                ):
                    break
                self._schedule(lambda current=review: self._hide(current))
        except Exception:
            # Any channel, scheduler or unexpected view lifecycle error denies.
            pass
        finally:
            self.close()
