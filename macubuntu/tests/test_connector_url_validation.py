"""Offline connector URL and fail-closed approval regressions."""

from types import SimpleNamespace

import pytest

from celina_pkg import config, net_policy
from celina_pkg.connectors import base
from celina_pkg.net_policy import URLPolicyError


@pytest.fixture
def connector(monkeypatch):
    monkeypatch.setattr(config, "is_web_comms_enabled", lambda: True)
    monkeypatch.setattr(
        config,
        "get_web_comms_allowed_hosts",
        lambda: [
            "93.184.216.34",
            "127.0.0.1",
            "169.254.169.254",
            "service.internal",
            "public.example",
            "mixed.example",
        ],
    )
    monkeypatch.setattr(
        net_policy,
        "default_dns_resolver",
        lambda host, port: {
            "public.example": ["93.184.216.34"],
            "mixed.example": ["93.184.216.34", "127.0.0.1"],
        }[host],
    )
    monkeypatch.setattr(
        base.net_policy, "safe_request", lambda *_a, **_k: pytest.fail("unexpected HTTP request")
    )
    return base.BaseConnector(
        base.ConnectorConfig("fixture", "Fixture"), approval_cb=lambda *_: True
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://93.184.216.34/",
        "https://127.0.0.1/",
        "https://169.254.169.254/latest/meta-data/",
        "https://service.internal/",
        "https://mixed.example/",
        "https://user:password@93.184.216.34/",
    ],
)
def test_rejects_allowlisted_non_public_or_unsafe_urls_before_open(connector, url):
    with pytest.raises(URLPolicyError):
        connector._http_request("GET", url, {})


def test_public_https_hostname_passes_both_gates_without_io(connector):
    connector._check_web_comms("https://public.example/")


def test_unlisted_public_host_still_denied(connector):
    with pytest.raises(URLPolicyError, match="not in web_comms.allowed_hosts"):
        connector._check_web_comms("https://unlisted.example/")


def test_disabled_web_comms_stays_fail_closed(connector, monkeypatch):
    monkeypatch.setattr(config, "is_web_comms_enabled", lambda: False)
    with pytest.raises(URLPolicyError, match="disabled"):
        connector._check_web_comms("https://public.example/")


@pytest.mark.fail_closed_boundary
def test_true_boolean_callback_does_not_run_sensitive_action(connector):
    connector.list_actions = lambda: [
        SimpleNamespace(
            name="send",
            description="Send",
            parameters={},
            risk_level=base.RiskLevel.SECURITY_SENSITIVE,
        )
    ]
    invoked = []
    result = connector._with_approval("send", {}, lambda: invoked.append(True))
    assert not result.success
    assert invoked == []
