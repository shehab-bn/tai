from contextlib import closing
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet

from tosai.core import audit, tenancy
from tosai.orchestrator import web_search
from test_org_isolation import tenants  # noqa: F401


def test_brave_key_configuration_and_official_endpoint(tenants, monkeypatch):
    _, _, alice, bob, platform, _ = tenants
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    transport = Mock(return_value={"web": {"results": [
        {"url": "https://example.com/", "title": "Example", "description": "Example result"},
    ]}})
    brave = web_search.BraveSearch(transport)
    with pytest.raises(web_search.SearchNotConfigured, match="not configured"):
        brave.search("test")
    transport.assert_not_called()

    endpoint = "/admin/web-search"
    for client in (alice, bob):
        assert client.get(endpoint).status_code == 403
        assert client.put(endpoint, json={"api_key": "denied"}).status_code == 403
    assert platform.put(endpoint, headers={"X-TosAI": "0"}, json={"api_key": "denied"}).status_code == 403
    secret = "synthetic-brave-credential"
    assert platform.put(endpoint, json={"api_key": secret}).json() == {"configured": True}
    assert platform.get(endpoint).json() == {"configured": True}
    with closing(tenancy.connect()) as con:
        assert secret.encode() not in con.execute("SELECT encrypted FROM web_search_key").fetchone()[0]
    assert secret not in repr(audit.tail())
    assert brave.search("a & b")[0]["title"] == "Example"
    transport.assert_called_once_with(
        "https://api.search.brave.com/res/v1/web/search?q=a+%26+b&count=5",
        headers={"Accept": "application/json", "X-Subscription-Token": secret},
    )


def test_daily_web_usage_is_platform_only(tenants, monkeypatch):
    from tosai.core import web_quota
    from types import SimpleNamespace

    org, _, alice, bob, platform, _ = tenants
    endpoint = "/admin/web-usage"
    assert alice.get(endpoint).status_code == bob.get(endpoint).status_code == 403
    assert platform.get(endpoint).json() == {"search": 0, "page": 0}
    monkeypatch.setattr(web_quota.plans, "assigned", lambda *_:
                        SimpleNamespace(web_tools=True, web_searches_per_day=5))
    web_quota.admit(org, "search")
    assert platform.get(endpoint).json() == {"search": 1, "page": 0}
