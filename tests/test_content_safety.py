from unittest.mock import AsyncMock

from tosai.core import audit
from tosai.orchestrator import content_safety

from test_org_isolation import EMAIL, PASSWORD, tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_suspend_revokes_one_org_without_affecting_another(tenants):
    org, other, alice, bob, platform, _ = tenants
    path = f"/admin/content-safety/orgs/{org}"
    assert alice.put(path, json={"suspended": True}).status_code == 403
    assert platform.put("/admin/content-safety/orgs/1", json={"suspended": True}).status_code == 403
    assert platform.put(path, json={"suspended": True}).json()["suspended"]
    assert alice.get("/me").status_code == 401
    assert bob.get("/me").json()["org_id"] == other
    assert alice.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 401
    assert platform.put(path, json={"suspended": False}).status_code == 200
    assert alice.get("/me").status_code == 401
    assert alice.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert any(row["event"] == "organization_suspension_set" for row in audit.tail())


def test_optional_moderation_is_fail_closed_and_content_free(tenants, monkeypatch):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(content_moderation=True)).status_code == 200
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    path = f"/sessions/{sid}/messages"
    text = "private test"
    assert alice.post(path, json={"text": text}).status_code == 503
    mocked = AsyncMock(return_value=False)
    monkeypatch.setattr(content_safety, "moderation_backend", lambda: mocked)
    assert alice.post(path, json={"text": text}).status_code == 422
    mocked.assert_awaited_once_with(text)
    assert not alice.get(f"/sessions/{sid}/events").json()["events"]
    recent = [row for row in audit.tail(org_id=org) if row["event"] == "content_review"]
    assert [row["result"] for row in recent] == ["refused"]
    assert text not in repr(recent)
