from contextlib import closing

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tosai.core import audit, tenancy
from tosai.orchestrator import api, state
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_share_snapshot_hashes_token_and_keeps_owner_scope(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    state.append(sid, {"type": "user", "text": "A synthetic question"}, org)
    state.append(sid, {"type": "assistant", "text": "An answer"}, org)
    state.append(sid, {"type": "assistant", "text": "Private", "private": True}, org)
    state.append(sid, {"type": "assistant", "text": "Could paraphrase private text"}, org)
    url = f"/sessions/{sid}/shares"
    assert alice.post(url, json={}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(chat_sharing=True, share_links=1,
                                                        share_views_per_day=1)).status_code == 200
    assert bob.post(url, json={}).status_code == 404
    assert alice.post(url, json={}, headers={"X-TosAI": "0"}).status_code == 403
    shared = alice.post(url, json={}).json()
    ident, token = shared["id"], shared["token"]
    assert len(token) == 43
    with closing(tenancy.connect()) as con:
        key, snapshot = con.execute("SELECT token_hash,snapshot FROM chat_shares").fetchone()
        assert len(key) == 64 and token not in key
        assert b"synthetic question" not in snapshot
    assert alice.post(url, json={}).status_code == 429
    assert bob.get("/settings/shares").json() == []
    assert bob.delete(f"/settings/shares/{ident}").status_code == 404
    assert "token" not in alice.get("/settings/shares").json()[0]
    state.append(sid, {"type": "user", "text": "New private message"}, org)
    public = TestClient(api.app)
    response = public.post("/public/chat-share", json={"token": token})
    assert [item["text"] for item in response.json()["messages"]] == ["A synthetic question", "An answer"]
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert public.post("/public/chat-share", json={"token": token}).status_code == 429
    assert alice.delete(f"/settings/shares/{ident}").status_code == 200
    assert public.post("/public/chat-share", json={"token": token}).status_code == 404
    assert token not in repr(audit.tail(org_id=org))
    assert "A synthetic question" not in repr(audit.tail(org_id=org))
    assert audit.verify(org_id=org)[0]


def test_share_refuses_tool_activity_secrets_and_invalid_public_requests(tenants, monkeypatch):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put("/admin/plans/starter", json=plan(chat_sharing=True)).status_code == 200

    def share(event):
        sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
        state.append(sid, {"type": "user", "text": "Hello"}, org)
        if event:
            state.append(sid, event, org)
        return alice.post(f"/sessions/{sid}/shares", json={})

    assert share({"type": "tool_result", "preview": "Sensitive"}).status_code == 422
    assert share({"type": "assistant", "text": "export API_KEY=synthetic"}).status_code == 422
    token = share(None).json()["token"]
    with closing(tenancy.connect()) as con, con:
        con.execute("UPDATE chat_shares SET expires=1")
    public = TestClient(api.app)
    assert public.post("/public/chat-share", json={"token": token}).status_code == 404
    invalid = public.post("/public/chat-share", json={"token": "x" * 200})
    assert invalid.status_code == 404 and "x" * 200 not in invalid.text
    monkeypatch.setattr(api.chat_shares, "rate_limit", lambda _: False)
    assert public.post("/public/chat-share", json={"token": token}).status_code == 429



def test_public_share_limits_only_well_formed_tokens_by_source(monkeypatch):
    from collections import Counter, deque

    shares = api.chat_shares
    monkeypatch.setattr(shares, "_RECENT", deque())
    monkeypatch.setattr(shares, "_PER_SOURCE", Counter())
    monkeypatch.setattr(shares, "_SOURCE_LIMIT", 2)
    monkeypatch.setattr(shares, "_GLOBAL_LIMIT", 3)
    path = "/public/chat-share"
    clients = [TestClient(api.app, client=(f"192.0.2.{n}", 50000)) for n in range(1, 4)]
    first, second, third = clients
    valid = {"token": "A" * 43}
    assert first.post(path, json={"token": "short"}).status_code == 404
    assert first.post(path, json=valid).status_code == 404
    assert first.post(path, json=valid).status_code == 404
    assert first.post(path, json=valid).status_code == 429
    assert second.post(path, json=valid).status_code == 404
    assert third.post(path, json=valid).status_code == 429
    assert third.post(path, json={"token": "short"}).status_code == 404
