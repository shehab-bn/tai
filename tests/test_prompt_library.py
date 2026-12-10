from contextlib import closing

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tosai.core import audit, tenancy, users
from tosai.orchestrator.api import app

from test_org_isolation import PASSWORD, tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_prompt_library_encryption_scope_limits_and_plan(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    path = "/settings/prompts"
    payload = {"title": "Review", "text": "Review the file for {{customer}}", "organization": False}
    assert alice.post(path, json=payload).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(prompt_library=True, saved_prompts_limit=1, max_users=3)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    users.add_user("member@example.com", "Member", "viewer", PASSWORD, org_id=org)
    member = TestClient(app, headers={"X-TosAI": "1"})
    assert member.post("/auth/login", json={"email": "member@example.com", "password": PASSWORD}).status_code == 200
    assert member.post(path, json={**payload, "organization": True}).status_code == 403
    assert alice.post(path, json={**payload, "text": "export API_KEY=synthetic-credential"}).status_code == 422
    mine = alice.post(path, json=payload).json()["id"]
    shared = alice.post(path, json={**payload, "organization": True, "starter": True}).json()["id"]
    assert alice.post(path, json=payload).status_code == 429
    assert alice.get(path).json()[0]["variables"] == ["customer"]
    assert member.get(path).json()[0]["id"] == shared
    assert bob.get(path).json() == []
    assert member.delete(f"{path}/{mine}").status_code == 404
    assert bob.delete(f"{path}/{shared}").status_code == 404
    with closing(tenancy.connect()) as con:
        values = con.execute("SELECT contents FROM prompt_library").fetchall()
        assert all(payload["text"].encode() not in raw for raw, in values)
    assert payload["text"] not in repr(audit.tail(org_id=org))
