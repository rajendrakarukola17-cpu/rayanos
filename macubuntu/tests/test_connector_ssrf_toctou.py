"""WP4: connector egress SSRF / DNS-TOCTOU adversarial tests — no network.

Every test drives the REAL code path (BaseConnector._http_request ->
net_policy.safe_request) with the DNS resolver and/or the HTTP transport
replaced by recording fakes. No packet ever leaves the host.

Attack classes covered:
  * DNS rebinding: resolver answers public at validation time, private later
    or at connect time (post-connect peer-IP verification, fail-closed)
  * redirect-to-metadata / redirect-to-loopback (and a legal redirect hop)
  * IPv4-mapped IPv6 literals (::ffff:x.x.x.x)
  * credentials in URL
  * CGNAT / metadata / loopback ranges
  * proxy environment variables are ignored (egress is direct-only)
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import config, net_policy  # noqa: E402
from celina_pkg.connectors import base  # noqa: E402
from celina_pkg.net_policy import URLPolicyError, is_forbidden_public_ip  # noqa: E402

PUBLIC_IP = "93.184.216.34"
METADATA_IP = "169.254.169.254"
LOOPBACK_IP = "127.0.0.1"


# ---------------------------------------------------------------- fakes ----


class _FakeRaw:
    def __init__(self, peer_ip: str):
        self._connection = SimpleNamespace(sock=SimpleNamespace(getpeername=lambda: (peer_ip, 443)))


class _FakeResponse:
    def __init__(
        self,
        status: int,
        body: bytes = b"{}",
        headers: dict | None = None,
        peer_ip: str = PUBLIC_IP,
    ):
        self.status_code = status
        self.body = body
        self.headers = headers if headers is not None else {"Content-Type": "application/json"}
        self.raw = _FakeRaw(peer_ip)

    def iter_content(self, chunk_size: int = 16384):
        yield self.body

    def close(self):
        pass


class _FakeSession:
    """Stands in for requests.Session; records calls, replays canned responses."""

    def __init__(self, responses: list[_FakeResponse]):
        self._responses = list(responses)
        self.calls: list[tuple[str, str, dict]] = []
        self.trust_env = True  # leak detector: our code must set this False

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if not self._responses:
            raise AssertionError("unexpected extra HTTP call")
        return self._responses.pop(0)


def _make_connector(monkeypatch, resolver):
    monkeypatch.setattr(config, "is_web_comms_enabled", lambda: True)
    monkeypatch.setattr(
        config,
        "get_web_comms_allowed_hosts",
        lambda: [
            "public.example",
            "cdn.public.example",
        ],
    )
    monkeypatch.setattr(net_policy, "default_dns_resolver", resolver)
    return base.BaseConnector(
        base.ConnectorConfig("fixture", "Fixture"),
        approval_cb=lambda *_: True,
    )


def _public_resolver(host, port):
    return {
        "public.example": [PUBLIC_IP],
        "cdn.public.example": [PUBLIC_IP],
    }[host]


# ---------------------------------------------------- DNS rebinding TOCTOU ----


def test_rebinding_between_gate_and_request_validation(monkeypatch):
    """Resolver flips public -> private after the gate check; request never happens."""
    answers = iter([[PUBLIC_IP], [METADATA_IP]])

    def flip_flop(host, port):
        return next(answers)

    conn = _make_connector(monkeypatch, flip_flop)
    session = _FakeSession([])  # any HTTP call would trip the fake
    with pytest.raises(URLPolicyError):
        conn._http_request(
            "GET",
            "https://public.example/",
            {},
            session=session,
            resolver=net_policy.default_dns_resolver,
        )
    assert session.calls == []


def test_rebinding_at_connect_time_is_caught_by_peer_check(monkeypatch):
    """DNS says public, the connected peer is forbidden (rebinding race) -> deny."""
    conn = _make_connector(monkeypatch, _public_resolver)
    session = _FakeSession([_FakeResponse(200, b'{"ok": true}', peer_ip=METADATA_IP)])
    with pytest.raises(URLPolicyError, match="rebinding"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


def test_rebinding_at_connect_time_loopback(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    session = _FakeSession([_FakeResponse(200, b"{}", peer_ip=LOOPBACK_IP)])
    with pytest.raises(URLPolicyError, match="rebinding"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


def test_peer_ip_outside_validated_set_rejected(monkeypatch):
    """Even a public-peer IP that differs from validation answer is rejected."""
    conn = _make_connector(monkeypatch, _public_resolver)
    session = _FakeSession([_FakeResponse(200, b"{}", peer_ip="203.0.113.99")])
    with pytest.raises(URLPolicyError, match="rebinding"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


# ---------------------------------------------------------------- redirects ----


def test_redirect_to_metadata_blocked_by_default(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    resp = _FakeResponse(302, b"", headers={"Location": f"https://{METADATA_IP}/latest/meta-data"})
    session = _FakeSession([resp])
    with pytest.raises(URLPolicyError, match="Redirects are blocked"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


def test_redirect_to_loopback_blocked_by_default(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    resp = _FakeResponse(302, b"", headers={"Location": "https://127.0.0.1/"})
    session = _FakeSession([resp])
    with pytest.raises(URLPolicyError, match="Redirects are blocked"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


def test_redirect_to_metadata_blocked_when_redirects_allowed(monkeypatch):
    """With allow_redirects=True every hop is revalidated: metadata hop denied."""

    def redirector(host, port):
        if host == "public.example":
            return [PUBLIC_IP]
        if host in {"metadata", "metadata.internal"}:
            return [METADATA_IP]
        raise URLPolicyError(f"DNS blocked for {host}")

    conn = _make_connector(monkeypatch, redirector)
    resp = _FakeResponse(302, b"", headers={"Location": "https://metadata/latest"})
    session = _FakeSession([resp])  # second hop must never be requested
    with pytest.raises(URLPolicyError):
        conn._http_request(
            "GET", "https://public.example/", {}, session=session, allow_redirects=True
        )
    assert len(session.calls) == 1


def test_legal_public_redirect_is_followed_and_revalidated(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    resp1 = _FakeResponse(302, b"", headers={"Location": "https://cdn.public.example/x"})
    resp2 = _FakeResponse(200, b'{"via": "cdn"}')
    session = _FakeSession([resp1, resp2])
    status, parsed, error = conn._http_request(
        "GET", "https://public.example/", {}, session=session, allow_redirects=True
    )
    assert status == 200
    assert parsed == {"via": "cdn"}
    assert [c[1] for c in session.calls] == [
        "https://public.example/",
        "https://cdn.public.example/x",
    ]


# ------------------------------------------------------------- IP literals ----


@pytest.mark.parametrize(
    "ip,forbidden",
    [
        ("127.0.0.1", True),
        ("10.0.0.4", True),
        ("172.16.3.2", True),
        ("192.168.1.1", True),
        ("169.254.169.254", True),  # cloud metadata / link-local
        ("100.64.0.1", True),  # CGNAT shared space
        ("0.0.0.0", True),  # unspecified
        ("::1", True),
        ("fe80::1", True),
        ("fd00::1", True),
        ("::ffff:127.0.0.1", True),  # IPv4-mapped loopback
        ("::ffff:169.254.169.254", True),
        ("::ffff:10.1.2.3", True),
        ("::ffff:100.64.0.9", True),
        ("::ffff:93.184.216.34", False),  # mapped PUBLIC address is allowed
        ("93.184.216.34", False),
    ],
)
def test_forbidden_ip_classification(ip, forbidden):
    is_bad, _reason = is_forbidden_public_ip(ip)
    assert is_bad is forbidden


def test_ipv4_mapped_ipv6_resolver_answer_rejected(monkeypatch):
    monkeypatch.setattr(net_policy, "default_dns_resolver", lambda host, port: ["::ffff:127.0.0.1"])
    monkeypatch.setattr(config, "is_web_comms_enabled", lambda: True)
    monkeypatch.setattr(config, "get_web_comms_allowed_hosts", lambda: ["public.example"])
    conn = base.BaseConnector(
        base.ConnectorConfig("fixture", "Fixture"), approval_cb=lambda *_: True
    )
    with pytest.raises(URLPolicyError):
        conn._check_web_comms("https://public.example/")


# ------------------------------------------------------------ URL-level -----


def test_credentials_in_url_rejected(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    with pytest.raises(URLPolicyError, match="credentials"):
        conn._check_web_comms("https://user:password@public.example/")


def test_http_scheme_rejected(monkeypatch):
    conn = _make_connector(monkeypatch, _public_resolver)
    with pytest.raises(URLPolicyError):
        conn._check_web_comms("http://public.example/")


# ------------------------------------------------------------------ proxy ----


def test_proxy_environment_variables_are_ignored(monkeypatch):
    """Ambient proxy config must not relay connector egress (trust_env=False)."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9/proxy")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9/proxy")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/nonexistent/ca.pem")
    captured = {}

    class _RecordingSession(_FakeSession):
        def __init__(self):
            super().__init__([_FakeResponse(200, b'{"ok": true}')])
            captured["session"] = self

        def request(self, method, url, **kwargs):
            return super().request(method, url, **kwargs)

    class _RecordingRequests:
        Session = _RecordingSession

    monkeypatch.setattr(base, "requests", _RecordingRequests)
    conn = _make_connector(monkeypatch, _public_resolver)
    status, parsed, _err = conn._http_request("GET", "https://public.example/", {})
    assert status == 200
    assert captured["session"].trust_env is False


# ------------------------------------------------------------ fail-closed ----


def test_peer_verification_failure_is_not_swallowed(monkeypatch):
    """If the connected peer cannot be verified, the request does not proceed."""
    conn = _make_connector(monkeypatch, _public_resolver)

    class _SocklessRaw:
        _connection = SimpleNamespace(sock=None)

    class _SocklessResponse(_FakeResponse):
        def __init__(self):
            super().__init__(200, b"{}")
            self.raw = _SocklessRaw()

    session = _FakeSession([_SocklessResponse()])
    with pytest.raises(URLPolicyError, match="peer"):
        conn._http_request("GET", "https://public.example/", {}, session=session)


# ------------------------------------------------- content-type allowlist ----


def test_vendor_github_json_content_type_accepted(monkeypatch):
    """GitHub's vendor media type must not be rejected as a policy violation."""
    conn = _make_connector(monkeypatch, _public_resolver)
    session = _FakeSession(
        [
            _FakeResponse(
                200,
                b'{"full_name": "o/r"}',
                headers={"Content-Type": "application/vnd.github+json"},
            )
        ]
    )
    status, parsed, _err = conn._http_request(
        "GET", "https://public.example/", {}, resolver=_public_resolver, session=session
    )
    assert status == 200
    assert parsed == {"full_name": "o/r"}


def test_unlisted_binary_content_type_fails_closed(monkeypatch):
    """An unlisted Content-Type is a hard policy error, never silently parsed."""
    conn = _make_connector(monkeypatch, _public_resolver)
    session = _FakeSession(
        [_FakeResponse(200, b"\x89PNG\r\n", headers={"Content-Type": "application/octet-stream"})]
    )
    with pytest.raises(URLPolicyError, match="Content-Type"):
        conn._http_request(
            "GET", "https://public.example/", {}, resolver=_public_resolver, session=session
        )
    assert len(session.calls) == 1
