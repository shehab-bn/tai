from contextlib import closing

import pytest
from cryptography.fernet import Fernet
from litellm import ModelResponse

from tosai.core import audit, tenancy
from tosai.orchestrator import model_catalog, router

from test_model_catalog import PROFILE, PROVIDER, ROUTE, provider, route
from test_org_isolation import tenants  # noqa: F401


@pytest.mark.asyncio
async def test_provider_pool_rotates_and_stops_using_legacy_key(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put(PROVIDER, json=provider()).status_code == 200
    assert platform.put(ROUTE, json=route()).status_code == 200
    key_route = f"{PROVIDER}/keys"
    for client in (alice, bob):
        assert client.get(key_route).status_code == 403
        assert client.post(key_route, json={"label": "unauthorized", "api_key": "synthetic"}).status_code == 403
    assert platform.post(key_route, headers={"X-TosAI": "0"},
                         json={"label": "bad", "api_key": "synthetic"}).status_code == 403
    keys = {"Primary": "synthetic-first-key-1234", "Backup": "synthetic-next-key-5678"}
    for label, key in keys.items():
        result = platform.post(key_route, json={"label": label, "api_key": key})
        assert result.status_code == 201
        assert key not in result.text
    with closing(tenancy.connect()) as con:
        rows = con.execute("SELECT ciphertext FROM ai_provider_keys").fetchall()
        assert all(key.encode() not in blob for key in keys.values() for blob, in rows)
    assert not any(key in repr(audit.tail()) for key in keys.values())
    entries = model_catalog.route_entries("fast", tools=False)
    assert entries[0]["credential_id"] != model_catalog.route_entries("fast", tools=False)[0]["credential_id"]

    class RateLimited(Exception):
        status_code = 429

    attempts = []

    async def respond(**args):
        attempts.append(args["api_key"])
        if args["api_key"] == entries[0]["api_key"]:
            raise RateLimited("synthetic upstream detail")
        return ModelResponse(choices=[{"message": {"content": "ok"}}],
                             usage={"prompt_tokens": 10, "completion_tokens": 5})

    monkeypatch.setattr(router.litellm, "acompletion", respond)
    answer, _ = await router.managed_complete(entries, [], [], PROFILE, identity=(org, "alice@example.com"))
    assert answer.content == "ok"
    assert attempts == [item["api_key"] for item in entries]
    saved = platform.get(key_route).json()
    assert all(item["requests"] == 1 for item in saved)
    assert saved[0]["hint"] == "1234"
    for item in saved:
        assert platform.delete(f"{key_route}/{item['id']}").status_code == 200
    assert model_catalog.route_entries("fast", tools=False) == []
