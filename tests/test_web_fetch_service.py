import base64
import io
import json
from unittest.mock import Mock

import pytest

from tosai.orchestrator import web_fetch_firewall, web_fetch_service


def exchange(body):
    response = io.BytesIO()
    web_fetch_service.serve(io.BytesIO(body), response)
    return json.loads(response.getvalue())


def test_worker_returns_only_bounded_transport_fields(monkeypatch):
    fetch = Mock(return_value=("https://public.example/a", "text/plain", b"sample"))
    monkeypatch.setattr(web_fetch_service, "fetch_page", fetch)
    assert exchange(b'{"url":"https://public.example/"}\n') == {
        "url": "https://public.example/a", "mime": "text/plain",
        "body": base64.b64encode(b"sample").decode(),
    }
    fetch.assert_called_once_with("https://public.example/", ipv4_only=True)


@pytest.mark.parametrize("body", [
    b"[" * 2000 + b"\n", b'{"url":"x","headers":{"Cookie":"x"}}\n',
    b'{"url":null}\n', b'{"url":"x"}', b" " * 8193 + b"\n",
])
def test_worker_rejects_invalid_frames_before_fetch(monkeypatch, body):
    fetch = Mock()
    monkeypatch.setattr(web_fetch_service, "fetch_page", fetch)
    assert exchange(body) == {"error": "Page could not be fetched."}
    fetch.assert_not_called()


def test_worker_does_not_return_exception_details(monkeypatch):
    fetch = Mock(side_effect=TimeoutError("internal details"))
    monkeypatch.setattr(web_fetch_service, "fetch_page", fetch)
    assert exchange(b'{"url":"https://public.example/"}\n') == {
        "error": "Page could not be fetched.",
    }


@pytest.mark.parametrize("blocked,resolver", [
    ("", "9.9.9.9"), ("2001:db8::/32", "9.9.9.9"), ("192.1.1.1", "127.0.0.1"),
    ("9.9.9.0/24", "9.9.9.9"), ("8.8.4.0/24; accept", "9.9.9.9"),
])
def test_firewall_rejects_missing_or_unsafe_configuration(blocked, resolver):
    with pytest.raises(ValueError):
        web_fetch_firewall.rules(blocked, resolver)


def test_firewall_default_denies_and_prioritizes_blocked_cidrs():
    policy = web_fetch_firewall.rules("8.8.4.0/24", "9.9.9.9")
    assert policy.count("policy drop") == 3
    assert "8.8.4.0/24" in policy and "169.254.0.0/16" in policy
    assert policy.index("ip daddr @denied4") < policy.index("tcp dport 443")
    assert "ip daddr 9.9.9.9 udp dport 53" in policy
