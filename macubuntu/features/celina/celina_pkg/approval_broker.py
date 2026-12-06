"""Approval broker state machine; NOT a deployable process isolation boundary.

Only trusted broker/UI code may hold this object. Channel authentication,
worker confinement and actuator isolation must be provided by a trusted host;
this module is not wired to production dispatch and cannot establish them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .approval_audit import ApprovalAudit


class ApprovalProtocolError(ValueError):
    """A request cannot be represented safely or exceeds broker limits."""


@dataclass(frozen=True, slots=True)
class ApprovalCard:
    request_id: str
    canonical_bytes: bytes
    payload_hash: str


@dataclass(frozen=True, slots=True)
class Grant:
    """An opaque random handle; a constructed object has no authority by itself."""

    handle: str


@dataclass(frozen=True, slots=True)
class DispatchOutcome:
    """Whether the action adapter returned, not proof of an external effect.

    Exceptions raised by an adapter propagate: it may already have had effects.
    """

    dispatched: bool
    value: Any = None


class _ApprovalSession:
    """In-process lifecycle state, not an authenticated or isolated identity."""

    __slots__ = ("owner", "revoked", "peer_alive", "delegate")

    def __init__(
        self,
        owner: ApprovalBroker,
        peer_alive: Callable[[], bool],
        delegate: _ApprovalSession | None = None,
    ) -> None:
        self.owner = owner
        self.revoked = False
        self.peer_alive = peer_alive
        # A composite binding may name the session whose holder is allowed to
        # spend the grant. Without it a grant could only be spent by the exact
        # session object that minted it, which the executor cannot present.
        self.delegate = delegate


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """Trusted host registration; not supplied by the requesting planner."""

    validate: Callable[[dict], dict]
    target: Callable[[dict], str]
    may_display: Callable[[dict], bool]
    execute: Callable[[dict], Any]
    risk: str
    scope: str


def _snapshot(value: Any, depth: int = 0) -> Any:
    """Validate and copy with shared limits, including repeated references."""
    remaining_nodes = 16384
    remaining_string_bytes = 65536

    def copy_value(item: Any, level: int) -> Any:
        nonlocal remaining_nodes, remaining_string_bytes
        remaining_nodes -= 1
        if remaining_nodes < 0:
            raise ApprovalProtocolError("payload node budget exceeded")
        if level > 20:
            raise ApprovalProtocolError("payload nesting limit exceeded")
        if item is None or type(item) is bool:
            return item
        if type(item) is int:
            if abs(item) > 2**53 - 1:
                raise ApprovalProtocolError("integer outside interoperable range")
            return item
        if type(item) is str:
            # Check characters first to avoid encoding a very large string.
            if len(item) > 16384:
                raise ApprovalProtocolError("string exceeds payload limit")
            try:
                size = len(item.encode("utf-8", errors="strict"))
            except UnicodeError as exc:
                raise ApprovalProtocolError("invalid Unicode") from exc
            if size > 16384:
                raise ApprovalProtocolError("string exceeds payload limit")
            remaining_string_bytes -= size
            if remaining_string_bytes < 0:
                raise ApprovalProtocolError("payload string budget exceeded")
            return item
        if type(item) is list:
            if len(item) > 1024:
                raise ApprovalProtocolError("too many items")
            return [copy_value(child, level + 1) for child in item]
        if type(item) is dict:
            if len(item) > 1024:
                raise ApprovalProtocolError("too many items")
            try:
                pairs = list(item.items())
            except RuntimeError as exc:
                raise ApprovalProtocolError("payload changed while copying") from exc
            if any(type(key) is not str for key, _ in pairs):
                raise ApprovalProtocolError("invalid object keys")
            return {
                copy_value(key, level + 1): copy_value(child, level + 1) for key, child in pairs
            }
        raise ApprovalProtocolError("unsupported payload type")

    return copy_value(value, depth)


def canonical_payload(tool: str, arguments: dict, target: str, risk: str, scope: str) -> bytes:
    """Serialize a strictly bounded, lossless JSON payload using escaped ASCII."""
    if any(type(value) is not str or not value for value in (tool, target, risk, scope)):
        raise ApprovalProtocolError("tool, target, risk and scope must be nonempty strings")
    if type(arguments) is not dict:
        raise ApprovalProtocolError("arguments must be an object")
    payload = {
        "version": 1,
        "tool": tool,
        "arguments": arguments,
        "target": target,
        "risk": risk,
        "scope": scope,
    }
    snapshot = _snapshot(payload)
    raw = json.dumps(
        snapshot, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    if len(raw) > 16384:
        raise ApprovalProtocolError("payload too large to review completely")
    return raw


def _log_audit_failure(operation: str) -> None:
    """Durable second signal: the audit log is the component that failed.

    The privileged state change has already been applied by the time this runs;
    this only makes the *missing record* visible somewhere other than the log.
    """
    try:
        print(  # noqa: T201 - deliberate operator-visible signal on stderr
            f"celina-approval-broker: AUDIT WRITE FAILED during {operation}; "
            "revocation applied but NOT recorded",
            file=sys.stderr,
            flush=True,
        )
    except Exception:
        pass


class ApprovalBroker:
    """Trusted-process state machine, with trusted UI and executor adapters.

    Never expose accept_ui_response to a planner or attacker. This class alone
    cannot authenticate a UI or enforce an OS security boundary.
    """

    def __init__(
        self,
        actions: Mapping[str, ActionSpec],
        *,
        clock: Callable[[], float] = time.monotonic,
        ttl: float = 60.0,
        audit: ApprovalAudit | None = None,
        require_session_binding: bool = False,
    ) -> None:
        if not math.isfinite(ttl) or not 0 < ttl <= 300:
            raise ValueError("invalid broker timeout")
        if type(require_session_binding) is not bool:
            raise ValueError("require_session_binding must be a bool")
        if audit is not None and type(audit) is not ApprovalAudit:
            raise ValueError("audit must be an ApprovalAudit sink or None")
        if any(
            type(name) is not str
            or not name
            or type(spec) is not ActionSpec
            or not all(
                callable(fn) for fn in (spec.validate, spec.target, spec.may_display, spec.execute)
            )
            or type(spec.risk) is not str
            or not spec.risk
            or type(spec.scope) is not str
            or not spec.scope
            for name, spec in actions.items()
        ):
            raise ValueError("invalid trusted action registration")
        self._actions = dict(actions)
        self._clock = clock
        self._ttl = ttl
        self.audit = audit
        # Deny-only hardening: when on, every grant must be bound to a live
        # session that the executor also holds. It can only turn approvals into
        # denials, never the reverse. Off keeps the legacy prototype semantics.
        self._require_session_binding = require_session_binding
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[ApprovalCard, float, str]] = {}
        self._grants: dict[str, tuple[bytes, float, str, _ApprovalSession | None]] = {}
        # Live sessions, so revoke_all() can reach every one of them. Never
        # exported; register/forget happen under self._lock.
        self._sessions: set[_ApprovalSession] = set()

    def _audit(self, kind: str, **fields: Any) -> bool:
        """Append one audit event; return False on sink failure (caller fails closed)."""
        if self.audit is None:
            return True
        try:
            self.audit.append(kind, **fields)
        except Exception:
            return False
        return True

    def _new_session(
        self, peer_alive: Callable[[], bool], delegate: _ApprovalSession | None = None
    ) -> _ApprovalSession:
        """Trusted channel only; probe must be nonblocking and not reenter broker."""
        if not callable(peer_alive):
            raise ValueError("invalid peer probe")
        if delegate is not None and (
            type(delegate) is not _ApprovalSession or delegate.owner is not self
        ):
            raise ValueError("invalid delegated session")
        session = _ApprovalSession(self, peer_alive, delegate)
        with self._lock:
            self._sessions.add(session)
        return session

    def _session_live_locked(self, session: _ApprovalSession | None) -> bool:
        """Check peer health under broker lock, revoking on failure or uncertainty."""
        if session is None:
            # Unbound legacy prototype calls have no channel liveness guarantee.
            # A session-bound broker refuses them: nothing can be verified about
            # the requestor, so the grant must not be spendable.
            return not self._require_session_binding
        if session.revoked:
            return False
        try:
            if session.peer_alive() is True:
                return True
        except Exception:
            pass
        session.revoked = True
        self._sessions.discard(session)
        self._grants = {
            handle: entry for handle, entry in self._grants.items() if entry[3] is not session
        }
        return False

    def _session_spendable_locked(
        self, bound: _ApprovalSession | None, presented: _ApprovalSession | None
    ) -> bool:
        """A grant is spendable only by the party that was bound at mint time.

        Deny-only: with session binding required, the minting session must be
        live *and* the executor must present either that session or the one it
        delegates to. Passing no session, or an unrelated one, denies. This
        closes "the grant outlives the requester": once the bound session is
        revoked, the grant is dead here even if a caller holds the handle.
        """
        if not self._session_live_locked(bound):
            return False
        if not self._require_session_binding:
            return True
        if presented is None:
            return False
        if presented is bound:
            return True
        if bound is None:
            return False
        return bound.delegate is presented

    def _burn_locked(self, handle: str, bound: _ApprovalSession | None) -> bool:
        """Consume a grant under the lock; False if someone else got it first."""
        if self._grants.pop(handle, None) is None:
            return False
        self._retire_binding_locked(bound)
        return True

    def _retire_binding_locked(self, bound: _ApprovalSession | None) -> None:
        """Forget a composite binding once its grant is spent or discarded."""
        if bound is None or bound.delegate is None:
            return
        self._sessions.discard(bound)

    def _prune(self, now: float) -> None:
        self._pending = {k: v for k, v in self._pending.items() if now < v[1]}
        expired = [k for k, v in self._grants.items() if not now < v[1]]
        for handle in expired:
            self._retire_binding_locked(self._grants[handle][3])
            del self._grants[handle]

    def create_request(self, tool: str, arguments: dict, *, principal: str) -> ApprovalCard:
        # The trusted transport must derive principal from authenticated peer identity.
        if type(principal) is not str or not principal or len(principal) > 256:
            raise ApprovalProtocolError("invalid authenticated principal")
        if type(tool) is not str or tool not in self._actions:
            raise ApprovalProtocolError("unknown or disabled tool")
        if type(arguments) is not dict:
            raise ApprovalProtocolError("arguments must be an object")
        spec = self._actions[tool]
        try:
            validated = _snapshot(spec.validate(_snapshot(arguments)))
            if type(validated) is not dict or spec.may_display(_snapshot(validated)) is not True:
                raise ApprovalProtocolError("unsafe or undisplayable request")
            target = spec.target(_snapshot(validated))
            raw = canonical_payload(tool, validated, target, spec.risk, spec.scope)
        except ApprovalProtocolError:
            raise
        except Exception as exc:
            raise ApprovalProtocolError("trusted action validation failed") from exc
        card = ApprovalCard(secrets.token_hex(32), raw, hashlib.sha256(raw).hexdigest())
        with self._lock:
            now = self._clock()
            self._prune(now)
            if len(self._pending) + len(self._grants) >= 128:
                raise ApprovalProtocolError("approval queue full")
            self._pending[card.request_id] = (card, now + self._ttl, principal)
            audited = self._audit(
                "request_created",
                request_id=card.request_id,
                tool=tool,
                payload_hash=card.payload_hash,
                target=target,
                principal=principal,
            )
            if not audited:
                self._pending.pop(card.request_id, None)
                raise ApprovalProtocolError("audit unavailable: refusing to create request")
        return card

    def accept_ui_response(
        self,
        request_id: str,
        payload_hash: str,
        decision: bool,
        *,
        session: _ApprovalSession | None = None,
    ) -> Grant | None:
        """Trusted UI handler only; a session object is NOT peer authentication."""
        if (
            type(request_id) is not str
            or type(payload_hash) is not str
            or type(decision) is not bool
            or (
                session is not None
                and (type(session) is not _ApprovalSession or session.owner is not self)
            )
        ):
            return None
        with self._lock:
            now = self._clock()
            self._prune(now)
            pending = self._pending.pop(request_id, None)
            if pending is None:
                self._audit("decision_ignored", request_id=request_id, reason="unknown_or_expired")
                return None
            card, deadline, principal = pending
            if (
                not decision
                or len(payload_hash) != 64
                or any(c not in "0123456789abcdef" for c in payload_hash)
                or not hmac.compare_digest(card.payload_hash, payload_hash)
                or not self._session_live_locked(session)
            ):
                self._audit(
                    "decision_denied",
                    request_id=request_id,
                    payload_hash=card.payload_hash if type(card) is ApprovalCard else None,
                    reason="mismatch_or_refusal",
                )
                return None
            if not self._audit(
                "decision_approved",
                request_id=request_id,
                payload_hash=card.payload_hash,
                principal=principal,
            ):
                return None
            handle = secrets.token_hex(32)
            self._grants[handle] = (card.canonical_bytes, deadline, principal, session)
            if not self._audit(
                "grant_minted",
                request_id=request_id,
                payload_hash=card.payload_hash,
                grant_sha256=hashlib.sha256(handle.encode("ascii")).hexdigest(),
                principal=principal,
            ):
                self._grants.pop(handle, None)
                return None
            return Grant(handle)

    def revoke_session(self, session: _ApprovalSession) -> None:
        """Revoke a trusted in-process session and its unspent grants.

        The final recheck can stop dispatch when revocation wins before that
        check; it cannot stop an operation that has already started. A real
        launcher must provide session authentication and worker confinement.
        """
        if type(session) is not _ApprovalSession or session.owner is not self:
            raise ValueError("invalid session identity")
        with self._lock:
            session.revoked = True
            self._sessions.discard(session)
            self._grants = {
                handle: entry for handle, entry in self._grants.items() if entry[3] is not session
            }
            self._audit("session_revoked")

    def revoke_all(self) -> bool:
        """Drop every pending request, every grant and revoke every session.

        Trusted-UI panic path. Revocation takes priority over logging here: the
        whole state is cleared *first*, under the lock, and the audit write is
        attempted afterwards. If that write fails the revocation STILL stands -
        the only thing lost is the record - and the failure is returned so the
        caller can raise a durable second signal (the audit log is what broke).
        Callers must not treat ``False`` as "nothing happened".

        Limit, stated plainly: a grant already inside an adapter's ``execute``
        cannot be recalled; the final recheck can only deny grants that have not
        reached actuation.
        """
        with self._lock:
            cleared = len(self._pending) + len(self._grants)
            self._pending.clear()
            self._grants.clear()
            revoked = list(self._sessions)
            for session in revoked:
                session.revoked = True
            self._sessions.clear()
        audited = self._audit("revoke_all", cleared=cleared, sessions=len(revoked))
        if not audited:
            # Deliberately after the state clear: never leave authority alive
            # because the log is unwritable.
            _log_audit_failure("revoke_all")
        return audited

    def execute(
        self,
        grant: Grant | None,
        canonical_bytes: bytes,
        *,
        principal: str,
        session: _ApprovalSession | None = None,
    ) -> Any:
        """Legacy prototype result: denial and a returned None are ambiguous."""
        return self.execute_checked(
            grant, canonical_bytes, principal=principal, session=session
        ).value

    def execute_checked(
        self,
        grant: Grant | None,
        canonical_bytes: bytes,
        *,
        principal: str,
        session: _ApprovalSession | None = None,
    ) -> DispatchOutcome:
        """Consume once and report whether the registered adapter returned.

        The host must authenticate the principal. A raised adapter exception
        propagates, and must not be interpreted as proof of no side effect.

        ``session`` is the executor's channel binding. When the broker requires
        session binding, omitting it (or presenting a session other than the one
        that minted the grant) denies; the grant cannot be spent detached from
        the requestor's connection.
        """
        denied = DispatchOutcome(False)
        if (
            type(grant) is not Grant
            or type(grant.handle) is not str
            or type(canonical_bytes) is not bytes
            or type(principal) is not str
            or (
                session is not None
                and (type(session) is not _ApprovalSession or session.owner is not self)
            )
        ):
            return denied
        with self._lock:
            now = self._clock()
            self._prune(now)
            # Deliberately a lookup, not a pop: the grant must stay visible to
            # revoke_all() until the decision to dispatch is final. Popping here
            # would let a revoke_all() that lands during the unlocked recheck
            # below miss this grant entirely, and execute would proceed.
            entry = self._grants.get(grant.handle, None)
            if entry is None:
                return denied
            raw, deadline, approved_principal, bound_session = entry
            if (
                principal != approved_principal
                or not hmac.compare_digest(raw, canonical_bytes)
                or not self._session_spendable_locked(bound_session, session)
            ):
                self._burn_locked(grant.handle, bound_session)
                self._audit(
                    "execute_denied",
                    tool=None,
                    reason="principal_bytes_or_session_mismatch",
                    grant_sha256=hashlib.sha256(grant.handle.encode("ascii")).hexdigest(),
                )
                return denied
        payload = json.loads(raw)
        action = self._actions[payload["tool"]]
        try:
            current_target = action.target(_snapshot(payload["arguments"]))
            if type(current_target) is not str or current_target != payload["target"]:
                with self._lock:
                    self._burn_locked(grant.handle, bound_session)
                self._audit("execute_denied", tool=payload.get("tool"), reason="target_changed")
                return denied
            # Recheck display policy on a fresh copy; this is not a complete
            # execution policy or atomic host binding.
            if action.may_display(_snapshot(payload["arguments"])) is not True:
                with self._lock:
                    self._burn_locked(grant.handle, bound_session)
                self._audit("execute_denied", tool=payload.get("tool"), reason="display_recheck")
                return denied
            with self._lock:
                # Final gate, still holding the lock and still owning the entry:
                # consume the grant here so revoke_all() and a concurrent execute
                # cannot both win.
                if not self._burn_locked(grant.handle, bound_session):
                    return denied
                if (
                    not self._session_spendable_locked(bound_session, session)
                    or not self._clock() < deadline
                ):
                    self._audit(
                        "execute_denied", tool=payload.get("tool"), reason="revoked_or_expired"
                    )
                    return denied
        except Exception:
            with self._lock:
                self._burn_locked(grant.handle, bound_session)
            self._audit("execute_denied", tool=payload.get("tool"), reason="recheck_error")
            return denied
        # Revocation or target identity can still change after the check and
        # before actuation; production needs an atomic host mechanism.
        if not self._audit(
            "execute_allowed",
            tool=payload["tool"],
            target=payload.get("target"),
            payload_hash=hashlib.sha256(raw).hexdigest(),
            principal=principal,
        ):
            return denied
        return DispatchOutcome(True, action.execute(payload["arguments"]))
