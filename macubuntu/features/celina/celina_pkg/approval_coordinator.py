"""Trusted-process approval flow prototype; not a deployment security boundary.

This module does not create or authenticate a UI, derive a principal, isolate a
worker, or protect actuators. A future trusted launcher must do those things.
Do not expose this object, its broker, or its channel to untrusted code. No
production routing path uses it.
"""
from __future__ import annotations

from typing import Any

from .approval_broker import ApprovalBroker, DispatchOutcome
from .approval_transport import BrokerUIChannel


class ApprovalCoordinator:
    """Compose one broker request, UI exchange, and broker-owned dispatch.

    ``principal`` must be derived by a trusted host from a genuinely
    authenticated session; accepting a requester-provided string is insecure.
    The caller must keep the channel alive for the duration of the request.
    """

    def __init__(self, broker: ApprovalBroker, channel: BrokerUIChannel, *, principal: str) -> None:
        if type(broker) is not ApprovalBroker or type(channel) is not BrokerUIChannel:
            raise ValueError("trusted broker and channel required")
        if type(principal) is not str or not principal or len(principal) > 256:
            raise ValueError("invalid authenticated principal")
        self._broker = broker
        self._channel = channel
        self._principal = principal

    def review_and_execute(self, tool: str, arguments: dict) -> DispatchOutcome:
        """Request review and dispatch the stored data if a grant is valid.

        Validation errors propagate. A denied/expired/disconnected request returns
        ``DispatchOutcome(False)``. If the adapter raises after entering, that
        exception propagates: the adapter may already have caused side effects.
        A returned outcome is not proof that an external operation succeeded.
        """
        card = self._broker.create_request(tool, arguments, principal=self._principal)
        grant = self._channel.request(self._broker, card)
        if grant is None:
            return DispatchOutcome(False)
        return self._broker.execute_checked(grant, card.canonical_bytes, principal=self._principal)
