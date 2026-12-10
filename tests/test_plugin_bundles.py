from cryptography.fernet import Fernet

from tosai.core import audit
from tosai.orchestrator import code_tools

from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan
from test_skill_catalog import archive


def test_plugin_enablement_requires_org_approved_pins_and_rejects_urls(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put("/admin/plans/starter", json=plan(skills=True, plugin_bundles=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    path = "/settings/skills"
    skill = alice.post(path, content=archive()).json()
    body = {"label": "Safe review", "description": "Reviewed skill instructions", "skills": [skill]}
    assert alice.post("/admin/plugins", json=body).status_code == 403
    assert platform.post("/admin/plugins", json={**body, "url": "https://127.0.0.1"}).status_code == 422
    rejected = platform.post("/admin/plugins", json={**body, "api_key": "synthetic-key-must-not-echo"})
    assert rejected.status_code == 422 and "synthetic-key-must-not-echo" not in rejected.text
    assert platform.post("/admin/plugins", json={**body, "connectors": ["https://example.test"]}).status_code == 422
    response = platform.post("/admin/plugins", json=body)
    assert response.status_code == 201, response.text
    bundle = response.json()["id"]
    endpoint = f"/settings/plugins/{bundle}"
    assert alice.put(endpoint, json={"enabled": True}).status_code == 403
    assert alice.put(path + "/approval", json={**skill, "approved": True}).status_code == 200
    assert alice.put(endpoint, json={"enabled": True}).json() == {"enabled": True}
    assert bob.put(endpoint, json={"enabled": True}).status_code == 403
    assert bob.get("/settings/plugins").json()[0]["enabled"] is False
    assert alice.get("/settings/plugins").json()[0]["enabled"] is True
    assert all("plugin" not in tool["function"]["name"] for tool in code_tools.definitions())
    assert any(item["event"] == "plugin_enablement_set" for item in audit.tail(org_id=org))
