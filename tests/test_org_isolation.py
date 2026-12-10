import asyncio
import time
from collections import defaultdict, deque
from contextlib import ExitStack, aclosing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tosai.core import audit, registry, tenancy, users
from tosai.orchestrator import agent, api, event_stream, identity, router
from tosai.orchestrator.agent import ApprovalRequest

PASSWORD = "synthetic org password"
EMAIL = "admin@example.com"
EMAIL_B = "admin-b@example.com"
STAFF_EMAIL = "staff@example.com"


@pytest.fixture
def tenants(monkeypatch):
    monkeypatch.setattr(identity, "_attempts", defaultdict(deque))
    monkeypatch.setenv("TOSAI_API_TOKENS", "legacy:staff-script:admin")
    a, b = tenancy.create_org("Customer A"), tenancy.create_org("Customer B")
    for org_id, email in ((a, EMAIL), (b, EMAIL_B)):
        users.add_user(email, f"Admin {org_id}", "admin", PASSWORD, org_id=org_id)
    users.add_user("only-b@example.com", "Viewer B", "viewer", PASSWORD, org_id=b)
    users.add_user("platform@example.com", "Platform", "viewer", PASSWORD, platform_admin=True)
    users.add_user(STAFF_EMAIL, "Staff admin", "admin", PASSWORD)
    with ExitStack() as stack:
        clients = [stack.enter_context(TestClient(api.app, headers={"X-TosAI": "1"}))]
        clients.extend(TestClient(api.app, headers={"X-TosAI": "1"}) for _ in range(3))
        for client in clients[1:]:
            stack.callback(client.close)
        for client, org, email in zip(clients, (a, b, 1, 1), (EMAIL, EMAIL_B, "platform@example.com", STAFF_EMAIL)):
            result = client.post("/auth/login", json={"email": email, "password": PASSWORD})
            assert result.status_code == 200
            assert result.json()["org_id"] == org
        yield a, b, *clients


def test_org_accounts_and_platform_privilege(tenants):
    a, b, alice, bob, platform, staff = tenants
    assert alice.get("/me").json()["platform_admin"] is False
    before = audit.tail(org_id=b)
    failed = alice.post("/auth/login", json={"email": EMAIL, "password": "wrong", "org_id": b})
    assert failed.status_code == 401
    assert failed.json()["detail"] == "Wrong email or password."
    assert alice.post("/auth/login", json={
        "email": EMAIL.upper(), "password": PASSWORD, "org_id": b,
    }).json()["org_id"] == a
    assert audit.tail(org_id=b) == before
    assert alice.get("/me").json()["org_id"] == a
    assert bob.get("/me", headers={"X-Org-ID": str(a)}).json()["org_id"] == b
    assert platform.get("/me").json()["role"] == "viewer"
    assert platform.get("/me").json()["platform_admin"] is True
    for client in (alice, bob, staff):
        assert client.get("/admin/orgs").status_code == 403
    assert [org["id"] for org in platform.get("/admin/orgs").json()] == [1, a, b]
    assert platform.get("/users").status_code == 403
    assert alice.get("/users").json()[0]["email"] == EMAIL
    assert len(alice.get("/users").json()) == 1
    for action, payload in (
        ("role", {"role": "operator"}),
        ("disable", {"disabled": True}),
        ("disable", {"disabled": False}),
        ("password", {"password": "new synthetic password"}),
    ):
        assert alice.post(f"/users/{action}", json={"email": "only-b@example.com", **payload}).status_code == 404
        assert staff.post(f"/users/{action}", json={"email": "platform@example.com", **payload}).status_code == 404
    assert alice.post("/users", json={"email": "only-b@example.com", "name": "Viewer A",
                                     "role": "viewer", "password": PASSWORD, "platform_admin": True,
                                     "org_id": b}).status_code == 409
    assert users.login("only-b@example.com", PASSWORD)[1].org_id == b
    with pytest.raises(users.LastActiveAdmin):
        users.set_disabled(EMAIL, True, org_id=a)
    assert alice.post("/auth/logout").status_code == 200
    assert alice.get("/me").status_code == 401
    assert bob.get("/me").json()["org_id"] == b


def test_org_chats_sse_and_approvals(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    original_frames = event_stream.frames

    async def first_frame(*args):
        async with aclosing(original_frames(*args)) as frames:
            yield await anext(frames)

    async def complete(messages, tools, profile, *, on_text, identity, on_resume):
        assert tools == []
        assert profile == router.CLIENT_PROFILE
        assert "SSH" not in messages[0]["content"]
        if messages[-1]["role"] == "user":
            forged = SimpleNamespace(id="forged", function=SimpleNamespace(
                name="infra_run_command", arguments='{"server":"dead","command":"uptime"}',
            ))
            return SimpleNamespace(content=None, tool_calls=[forged]), "fake-local"
        assert messages[-1]["content"] == "Tools are unavailable in this chat."
        await on_text("fake-local", "reply")
        return SimpleNamespace(content="reply", tool_calls=[]), "fake-local"

    def forbidden(*args, **kwargs):
        pytest.fail("Client request reached the staff registry or tool launcher")

    monkeypatch.setattr(api, "load_servers", forbidden)
    monkeypatch.setattr(agent, "server_config", forbidden)
    monkeypatch.setattr(router, "complete", complete)
    monkeypatch.setattr(event_stream, "frames", first_frame)
    assert alice.get("/servers").json() == []
    assert alice.post("/policy/check", json={"command": "uptime"}).json()["risk"] == "read"
    assert alice.post("/sessions", json={"profile": "cloud"}).status_code == 422
    sid = alice.post("/sessions", json={"org_id": b}).json()["id"]
    assert alice.get("/sessions").json()[0]["id"] == sid
    for client in (bob, platform):
        assert client.get("/sessions").json() == []
        assert client.get(f"/sessions/{sid}/events").status_code == 404
        assert client.get(f"/sessions/{sid}/stream", headers={"Last-Event-ID": "1"}).status_code == 404
        assert client.post(f"/sessions/{sid}/messages", json={"text": "cross-org"}).status_code == 404
    assert alice.post(f"/sessions/{sid}/messages", json={"text": "tenant message"}).status_code == 202
    for _ in range(100):
        if not alice.get(f"/sessions/{sid}/events").json()["busy"]:
            break
        time.sleep(0.01)
    resumed = alice.get(f"/sessions/{sid}/stream", headers={"Last-Event-ID": "1"})
    assert '"type": "done"' in resumed.text
    assert "tenant message" not in resumed.text

    req = ApprovalRequest("tenant-approval", sid, "synthetic", {}, "change", "fixture")

    async def approval():
        task = asyncio.create_task(api._web_approver(req, a))
        await asyncio.sleep(0)
        return task

    waiter = alice.portal.call(approval)
    assert bob.get("/approvals").json() == []
    assert bob.post(f"/approvals/{req.id}", json={"approve": True}).status_code == 404
    assert alice.get("/approvals").json()[0]["id"] == req.id
    assert alice.post(f"/approvals/{req.id}", json={"approve": False}).status_code == 200

    async def result():
        return await waiter

    assert alice.portal.call(result) == (False, EMAIL)


def test_org_audit_and_cloud_staff_boundary(tenants, monkeypatch):
    a, b, alice, bob, platform, staff = tenants
    audit.record("read", EMAIL, server="alpha", org_id=a)
    audit.record("read", EMAIL_B, server="beta", org_id=b)
    for client, region, own, other in [(alice, a, "alpha", "beta"), (bob, b, "beta", "alpha")]:
        for export in (False, True):
            payload = client.get("/audit", params={"export": export, "user": EMAIL if region == a else EMAIL_B, "org_id": b}).json()
            assert payload["chain_ok"]
            assert {row["org_id"] for row in payload["records"]} == {region}
            assert own in str(payload) and other not in str(payload)
    assert platform.get("/audit?export=true").status_code == 403
    assert "alpha" not in staff.get("/audit?export=true").text
    assert "beta" not in staff.get("/audit?export=true").text

    def forbidden():
        pytest.fail("Cloud mode tried to read the staff registry")

    monkeypatch.setattr(api, "load_servers", forbidden)
    monkeypatch.setattr(registry, "registry_path", forbidden)
    monkeypatch.setenv("TOSAI_MODE", "cloud")
    assert registry.load_servers() == {}
    assert staff.get("/servers").json() == []
    assert staff.get("/me", headers={"Authorization": "Bearer legacy"}).status_code == 401
