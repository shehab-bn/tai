from contextlib import closing
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from tosai.core import audit, tenancy
from tosai.orchestrator import client_api, router

from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_client_api_key_is_hashed_org_bound_revocable_and_chat_only(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    path = "/settings/client-api"
    assert alice.post(path, json={"label": "App"}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(client_api=True, requests_per_minute=2)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert alice.post(path, json={"label": "App"}).status_code == 403
    assert platform.put(f"/admin/spend/{org}", json={"monthly": 20000, "daily": 10000}).status_code == 200
    response = alice.post(path, json={"label": "App"})
    assert response.status_code == 201, response.text
    record = response.json()
    secret = record["secret"]
    headers = {"Authorization": f"Bearer {secret}"}
    with closing(tenancy.connect()) as con:
        digest, = con.execute("SELECT digest FROM client_api_keys").fetchone()
        assert digest == client_api._hash(secret) and secret not in digest
    assert secret not in alice.get(path).text and secret not in repr(audit.tail(org_id=org))
    assert bob.get(path).json()["keys"] == []
    assert bob.delete(f"{path}/{record['id']}").status_code == 404
    assert alice.get("/me", headers=headers).status_code == 401

    async def respond(chain, messages, tools, profile, **options):
        assert not tools and profile == PROFILE and options["identity"][0] == org
        assert messages[0]["role"] == "system"
        if publish := options.get("on_text"):
            await publish("private-provider-model", "Streamed answer.")
        return NS(content="Synthetic answer.", tool_calls=[]), "private-provider-model"

    mocked = AsyncMock(side_effect=respond)
    monkeypatch.setattr(router, "managed_complete", mocked)
    endpoint = "/v1/chat/completions"
    body = {"model": PROFILE, "messages": [{"role": "user", "content": "Synthetic input."}]}
    assert bob.post(endpoint, json=body).status_code == 401
    assert alice.post(endpoint, headers=headers, json={**body, "tools": []}).status_code == 422
    assert alice.post(endpoint, headers=headers, json={**body, "model": "outside-plan"}).status_code == 403
    answer = alice.post(endpoint, headers=headers, json=body)
    assert answer.status_code == 200, answer.text
    assert answer.json()["choices"][0]["message"]["content"] == "Synthetic answer."
    streamed = alice.post(endpoint, headers=headers, json={**body, "stream": True})
    assert "Streamed answer." in streamed.text and "[DONE]" in streamed.text
    assert "private-provider-model" not in answer.text + streamed.text
    assert alice.get("/v1/usage", headers=headers).json() == {"request_count": 2}
    assert alice.post(endpoint, headers=headers, json=body).status_code == 429
    assert mocked.await_count == 2
    assert alice.delete(f"{path}/{record['id']}").status_code == 200
    assert alice.post(endpoint, headers=headers, json=body).status_code == 401
