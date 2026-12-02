"""Celina AI (Celly) - Connector Base Framework (Update 23)

Adapted from MausBot concepts (Apache-2.0, github.com/milind-soni/OpenMausBot)
to Python. No TypeScript code port.

Design:
- Connectors live OUTSIDE Gear 0, NOT in the Gear 0 dispatch chain
- Opt-in only — each connector requires explicit credential setup
- Allow/Deny permission broker for risky actions (MausBot permission cards)
- No webhook server — polling/schedule-based only
- No exponential backoff/jitter — bounded retry on 429/5xx only
- 102-tool contract preserved: connectors add tools only via explicit version delta
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import requests

from celina_pkg import config, evidence
from celina_pkg import approval
from celina_pkg.approval import RiskLevel
from celina_pkg.config import atomic_write_private_text
from celina_pkg import net_policy
from celina_pkg.net_policy import (
    DEFAULT_ALLOWED_CONTENT_TYPES,
    URLPolicyError,
    validate_public_url,
    validate_web_comms_host,
)


# Response Content-Type allowlist for connector egress.
#
# net_policy.safe_request enforces exact-match membership in the allowlist it
# is given, and DEFAULT_ALLOWED_CONTENT_TYPES is a public-web oriented set.
# The shipped connectors advertise/return vendor structured-JSON types
# (GitHub: application/vnd.github+json — see connectors/github.py). Without
# widening the set here, every GitHub API call would fail closed on a valid
# JSON response. Widening net_policy.DEFAULT_ALLOWED_CONTENT_TYPES itself is
# out of scope (protected module), so the vendor types our connectors use
# are added explicitly. Anything else still fails closed with a clear error.
_CONNECTOR_ALLOWED_CONTENT_TYPES = frozenset(DEFAULT_ALLOWED_CONTENT_TYPES) | {
    "application/vnd.github+json",
    "application/vnd.github.v3+json",
    "application/problem+json",  # RFC 7807 API error bodies
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """LEGACY redirect handler kept for API compatibility only.

    The connector HTTP path no longer uses urllib; redirect validation happens
    in net_policy.safe_request (each hop revalidated against the public-IP
    policy, or denied outright when allow_redirects=False). This class must not
    be wired back in.
    """

    def redirect_request(  # type: ignore[no-untyped-def]  # overrides urllib.request.HTTPRedirectHandler.redirect_request; complex stdlib types
        self,
        req,
        fp,
        code,
        msg,
        headers,
        newurl,
    ):
        raise URLPolicyError(f"HTTP redirect to {newurl} blocked (redirects not allowed).")


# ------------------------------------------------------------------
# URL path-segment validation (path-traversal / injection defense)
# ------------------------------------------------------------------
# Characters that are never allowed in a URL path segment: path separators,
# URL-encoding marker, query/fragment delimiters, control chars, space, DEL.
_UNSAFE_PATH = re.compile(r"[/%\\?#\x00-\x20\x7f]")
_MAX_PATH_SEGMENT_LEN = 200


def _validate_path_segment(segment: Any, field_name: str = "segment") -> str:
    """Validate a single URL path segment against traversal/injection.

    Blocks / \\ % ? # control characters spaces and DEL — anything that
    could alter URL structure, escape the intended API path, or smuggle
    encoded traversal payloads. Rejects . and .. and caps length at 200
    chars. Otherwise permissive: base64url IDs (with = / + padding),
    UUIDs, and slug-style IDs all pass through.

    Raises ValueError if the segment is unsafe.
    """
    if not isinstance(segment, str):
        raise ValueError(f"{field_name} must be a string, got {type(segment).__name__}")
    if not segment:
        raise ValueError(f"{field_name} must not be empty")
    if len(segment) > _MAX_PATH_SEGMENT_LEN:
        raise ValueError(f"{field_name} exceeds {_MAX_PATH_SEGMENT_LEN} characters")
    if segment in {".", ".."}:
        raise ValueError(f"{field_name} '{segment}' is not a valid path segment")
    if _UNSAFE_PATH.search(segment):
        blocked = "/, %, backslash, ?, #, control chars, space, DEL"
        raise ValueError(
            f"{field_name} contains unsafe characters (blocked: {blocked}): {segment!r}"
        )
    return segment


class ConnectorStatus(str, Enum):
    NOT_CONFIGURED = "not_configured"
    CONFIGURED = "configured"
    AUTHORIZING = "authorizing"
    ERROR = "error"
    DISABLED = "disabled"


@dataclass(frozen=True)
class ConnectorConfig:
    """Immutable configuration for a single connector instance."""

    name: str  # e.g. "linear", "github", "gmail"
    display_name: str  # human-readable name
    oauth_authorize_url: str | None = None
    oauth_token_url: str | None = None
    oauth_scopes: tuple[str, ...] = ()
    oauth_client_id_env: str | None = None
    oauth_client_secret_env: str | None = None
    api_base_url: str | None = None
    # Per-action risk levels: action_name -> RiskLevel
    action_risk_map: dict[str, RiskLevel] = field(default_factory=dict)
    # Actions that are read-only and never require Allow/Deny
    read_only_actions: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ConnectorAction:
    """A single action a connector can perform."""

    name: str  # e.g. "list_issues", "create_issue"
    description: str
    parameters: dict[str, Any]  # JSON Schema for parameters
    risk_level: RiskLevel = RiskLevel.READ_ONLY


@dataclass
class ActionResult:
    """Result of executing a connector action."""

    success: bool
    data: Any = None
    error: str | None = None
    action: str = ""
    connector: str = ""
    requires_approval: bool = False
    approved: bool = False


class AllowDenyGate:
    """Legacy connector gate; risky actions fail closed without a trusted broker.

    Read-only actions pass through. A caller-supplied callback is not authority.
    """

    def __init__(self, approval_cb: Callable[[str, str], bool] | None = None):
        self._approval_cb = approval_cb
        self._pending: dict[str, dict[str, Any]] = {}

    def requires_approval(self, risk_level: RiskLevel) -> bool:
        """Return True if an action at this risk level needs Allow/Deny."""
        return risk_level not in {
            RiskLevel.READ_ONLY,
        }

    def request_approval(
        self,
        action_name: str,
        connector_name: str,
        risk_level: RiskLevel,
        params: dict[str, Any],
    ) -> bool:
        """Show an Allow/Deny card for a risky action.
        Returns True if approved, False if denied.
        """
        if not self.requires_approval(risk_level):
            return True
        if self._approval_cb is None:
            return False
        try:
            approved = bool(
                self._approval_cb(
                    f"Approve {action_name}?",
                    f"{connector_name}: {action_name} ({risk_level.value}) {params}",
                )
            )
        except Exception:
            return False
        # A caller-provided Boolean callback is not an authenticated grant,
        # but the shared test issuer seam governs the legacy path.
        return approved and approval._trusted_issuer_available()  # noqa: SLF001  # Shared issuer seam.

    def register_pending(self, action_id: str, action: dict[str, Any]) -> None:
        """Register a pending approval (for asynchronous flows)."""
        self._pending[action_id] = {
            "action": action,
            "created_at": time.monotonic(),
        }

    def resolve_pending(self, action_id: str, approved: bool) -> dict[str, Any] | None:
        """Resolve a pending approval. Returns the action if approved, None otherwise."""
        pending = self._pending.pop(action_id, None)
        if pending is None or not approved:
            return None
        # A supplied Boolean is not a broker-issued authorization.
        if not approval._trusted_issuer_available():  # noqa: SLF001  # Shared issuer seam.
            return None
        action = pending["action"]
        return action if isinstance(action, dict) else None


class BaseConnector:
    """Base class for all Celina connectors.

    Subclasses must implement:
    - is_configured() -> bool
    - list_actions() -> list[ConnectorAction]
    - execute_action(action_name, params) -> ActionResult
    - configure(credentials) -> bool
    """

    def __init__(
        self, config: ConnectorConfig, approval_cb: Callable[[str, str], bool] | None = None
    ):
        self._config = config
        self._gate = AllowDenyGate(approval_cb)
        self._status = ConnectorStatus.NOT_CONFIGURED
        self._last_error: str | None = None
        self._credential_path: Path | None = None

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------
    @property
    def name(self) -> str:
        return self._config.name

    @property
    def display_name(self) -> str:
        return self._config.display_name

    @property
    def status(self) -> ConnectorStatus:
        return self._status

    @property
    def last_error(self) -> str | None:
        return self._last_error

    # ------------------------------------------------------------------
    # Credential storage (local-first, ~/.celina/storage/connectors/)
    # ------------------------------------------------------------------
    def _credential_dir(self) -> Path:
        base = config.CONFIG_DIR / "connectors"
        base.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(base, 0o700)
        except OSError:
            pass
        return base

    def _credential_file(self) -> Path:
        if self._credential_path is None:
            self._credential_path = self._credential_dir() / f"{self.name}.json"
            try:
                os.chmod(self._credential_path, 0o600) if self._credential_path.exists() else None
            except OSError:
                pass
        return self._credential_path

    def _load_credentials(self) -> dict[str, str] | None:
        """Load stored credentials (never returns secret values in status output)."""
        try:
            cf = self._credential_file()
            if not cf.exists():
                return None
            data = json.loads(cf.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            return data
        except Exception:
            return None

    def _save_credentials(self, credentials: dict[str, str]) -> None:
        """Persist credentials atomically with mode 0600 (no plaintext race window)."""
        cf = self._credential_file()
        atomic_write_private_text(cf, json.dumps(credentials, indent=2, ensure_ascii=False) + "\n")

    def _clear_credentials(self) -> None:
        """Remove stored credentials."""
        try:
            cf = self._credential_file()
            if cf.exists():
                cf.unlink()
        except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
            pass

    # ------------------------------------------------------------------
    # Safe URL path building (path-traversal defense)
    # ------------------------------------------------------------------
    @classmethod
    def _build_path(cls, *segments: Any) -> str:
        """Join validated path segments into a leading-slash URL path.

        Each segment is run through _validate_path_segment before joining,
        so no caller can inject `../`, `%2e%2e`, or other traversal payloads
        through user-supplied IDs (message_id, page_id, owner, repo, …).
        """
        safe = "/".join(
            _validate_path_segment(s, f"path segment {i}") for i, s in enumerate(segments)
        )
        return "/" + safe

    # ------------------------------------------------------------------
    # Abstract interface (subclasses implement)
    # ------------------------------------------------------------------
    def is_configured(self) -> bool:
        """Return True if this connector has valid credentials."""
        raise NotImplementedError

    def list_actions(self) -> list[ConnectorAction]:
        """Return all actions this connector can perform."""
        raise NotImplementedError

    def execute_action(self, action_name: str, params: dict[str, Any]) -> ActionResult:
        """Execute an action, applying Allow/Deny for risky operations."""
        raise NotImplementedError

    def configure(self, credentials: dict[str, str]) -> bool:
        """Store credentials and mark configured."""
        raise NotImplementedError

    def deconfigure(self) -> bool:
        """Remove credentials and mark not configured."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Status (safe for display — never exposes credential values)
    # ------------------------------------------------------------------
    def status_row(self) -> dict[str, Any]:
        """Return a safe status summary for /connectors or UI display."""
        is_cfg = self.is_configured()
        return {
            "name": self.name,
            "display_name": self.display_name,
            "configured": is_cfg,
            "status": "configured" if is_cfg else "not_configured",
            "last_error": self.last_error,
            "actions": [a.name for a in self.list_actions()],
            "read_only_actions": sorted(self._config.read_only_actions),
        }

    # ------------------------------------------------------------------
    # Protected helpers
    # ------------------------------------------------------------------
    def _set_error(self, message: str) -> None:
        self._last_error = message
        self._status = ConnectorStatus.ERROR

    # ------------------------------------------------------------------
    # Web comms gating (outbound HTTP)
    # ------------------------------------------------------------------
    def _check_web_comms(self, url: str) -> None:
        """Reject disabled, non-allowlisted or non-public outbound URLs."""
        if not config.is_web_comms_enabled():
            raise URLPolicyError(
                f"web_comms is disabled — outbound call to {url} blocked. "
                "Set CELINA_WEB_COMMS_ENABLED=1 and configure allowed_hosts in neural-schema.json.",
            )
        validate_web_comms_host(url)
        validate_public_url(url)

    def _clear_error(self) -> None:
        self._last_error = None
        if self._status == ConnectorStatus.ERROR:
            self._status = (
                ConnectorStatus.CONFIGURED
                if self.is_configured()
                else ConnectorStatus.NOT_CONFIGURED
            )

    def _with_approval(
        self, action_name: str, params: dict[str, Any], fn: Callable[[], ActionResult]
    ) -> ActionResult:
        """Run an action through the Allow/Deny gate if it requires approval."""
        action = next((a for a in self.list_actions() if a.name == action_name), None)
        risk_level = action.risk_level if action else RiskLevel.SECURITY_SENSITIVE

        if not self._gate.requires_approval(risk_level):
            result = fn()
            if result.success and risk_level != RiskLevel.READ_ONLY:
                self._record_execution(action_name, params, result)
            return result

        approved = self._gate.request_approval(action_name, self.name, risk_level, params)
        if not approved:
            return ActionResult(
                success=False,
                error="Denied by user (Allow/Deny gate)",
                action=action_name,
                connector=self.name,
                requires_approval=True,
                approved=False,
            )

        result = fn()
        result.approved = True
        result.requires_approval = True
        if result.success and risk_level != RiskLevel.READ_ONLY:
            self._record_execution(action_name, params, result)
        return result

    def _record_execution(
        self, action_name: str, params: dict[str, Any], result: ActionResult
    ) -> None:
        """Log a mutating connector execution to the evidence ledger."""
        try:
            evidence.EvidenceLedger().record_execution(
                tool_name=f"connector.{self.name}.{action_name}",
                arguments=params,
                result_text=json.dumps(result.data) if result.data else str(result.error),
                tier="tier2",
                policy_decision="allow" if result.success else "deny",
                event_type="connector_execution",
                actor_identity=str(config.HOME),
            )
        except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
            pass  # Evidence logging is best-effort; never break the connector flow

    # ------------------------------------------------------------------
    # Bounded HTTP helper (no exponential backoff/jitter)
    # ------------------------------------------------------------------
    # Connector egress is direct-only: a fresh trust_env=False session per
    # request ignores HTTP(S)_PROXY / REQUESTS_CA_BUNDLE environment variables.
    # Ambient proxies must never silently relay connector traffic (they would
    # void both destination validation and peer verification).
    @staticmethod
    def _direct_session() -> "requests.Session":
        session = requests.Session()
        session.trust_env = False
        return session

    _RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

    def _http_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any] | None = None,
        timeout: int = 10,
        max_bytes: int = 2 * 1024 * 1024,
        allow_redirects: bool = False,
        *,
        resolver: Any = None,
        session: Any = None,
    ) -> tuple[int, dict[str, Any] | None, str | None]:
        """Execute a bounded HTTP request with SSRF, redirect, and size controls.

        Returns (status_code, parsed_json_or_None, error_detail_or_None).

        Security properties (delegates to net_policy.safe_request):
        - HTTPS only; embedded credentials rejected; non-443 blocked.
        - DNS resolved at request time and EVERY resolved IP verified public;
          a post-connect peer-IP verification (fail-closed) detects rebinding
          to a forbidden address even if the resolver raced.
        - Redirects are denied outright by default; when allow_redirects=True,
          every hop is revalidated against the same public-IP policy.
        - Proxies from the environment are ignored (trust_env=False); egress is direct.
        - Response body capped at max_bytes; Content-Type allowlist enforced.
        - Mutating methods are never retried; GET/HEAD retry at most 3x on 429/5xx.
        """
        self._check_web_comms(url)

        req_headers = dict(headers)
        if payload is not None:
            req_headers["Content-Type"] = "application/json"

        method_u = method.upper()
        is_mutating = method_u in {"POST", "PUT", "PATCH", "DELETE"}
        max_attempts = 1 if is_mutating else 3
        own_session = session if session is not None else self._direct_session()

        for attempt in range(max_attempts):
            try:
                resp = net_policy.safe_request(
                    method_u,
                    url,
                    policy="public",
                    allow_redirects=allow_redirects,
                    max_redirects=5 if allow_redirects else 0,
                    max_bytes=max_bytes,
                    timeout=(5.0, float(timeout)),
                    headers=req_headers,
                    json_body=payload,
                    resolver=resolver,
                    session=own_session,
                    fail_closed_peer_ip=True,
                    allowed_content_types=_CONNECTOR_ALLOWED_CONTENT_TYPES,
                )
            except URLPolicyError:
                # Hard policy block (validation, redirect, rebinding, size, type): never retried.
                raise
            except Exception as exc:
                if not is_mutating and attempt < max_attempts - 1:
                    continue
                return 0, None, str(exc)[:500]
            status = int(resp.status_code)
            body_text = resp.body.decode("utf-8", errors="replace") if resp.body else ""
            if status >= 400:
                if (
                    not is_mutating
                    and status in self._RETRYABLE_STATUS
                    and attempt < max_attempts - 1
                ):
                    continue
                return status, None, body_text[:500] or None
            try:
                parsed = json.loads(body_text) if body_text else None
            except json.JSONDecodeError:
                parsed = None
            return status, parsed, None
        return 0, None, None

    def _http_get(
        self,
        url: str,
        headers: dict[str, str],
        timeout: int = 10,
        max_bytes: int = 2 * 1024 * 1024,
        allow_redirects: bool = False,
    ) -> tuple[int, dict[str, Any] | None]:
        """Simple GET with bounded retry on 429/5xx (max 3 attempts, no sleep on 429).

        Redirects are blocked; response body is capped at max_bytes.
        Returns (status_code, parsed_json_or_None).
        """
        status, parsed, _error = self._http_request(
            "GET",
            url,
            headers,
            timeout=timeout,
            max_bytes=max_bytes,
            allow_redirects=allow_redirects,
        )
        return status, parsed

    def _http_post(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout: int = 10,
        max_bytes: int = 2 * 1024 * 1024,
        allow_redirects: bool = False,
    ) -> tuple[int, dict[str, Any] | None]:
        """Simple POST — never retried (mutating). Redirects blocked; body capped.

        Returns (status_code, parsed_json_or_None).
        """
        status, parsed, _error = self._http_request(
            "POST",
            url,
            headers,
            payload=payload,
            timeout=timeout,
            max_bytes=max_bytes,
            allow_redirects=allow_redirects,
        )
        return status, parsed
