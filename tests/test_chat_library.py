from tosai.orchestrator import state

from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_chat_library_is_owner_scoped_and_export_omits_tool_payloads(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert alice.get("/chat-library").status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(chat_library=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    session = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    state.append(session, {"type": "user", "text": "Synthetic project question"}, org)
    state.append(session, {"type": "tool_result", "preview": "PRIVATE TOOL PAYLOAD"}, org)
    state.append(session, {"type": "assistant", "text": "Synthetic answer"}, org)
    path = f"/sessions/{session}"
    assert bob.patch(path + "/library", json={"title": "Cross-org"}).status_code == 404
    assert bob.get(path + "/export").status_code == 404
    assert bob.put(path + "/feedback", json={"event": 2, "vote": "up"}).status_code == 404
    assert not bob.get("/chat-library", params={"q": "question"}).json()
    assert alice.patch(path + "/library", json={"title": "Changed", "pinned": True},
                       headers={"X-TosAI": "0"}).status_code == 403
    assert alice.patch(path + "/library", json={"title": "Changed", "pinned": True}).status_code == 200
    row, = alice.get("/chat-library", params={"q": "question"}).json()
    assert row["pinned"] and row["title"] == "Changed"
    export = alice.get(path + "/export")
    assert export.headers["Content-Disposition"].startswith("attachment")
    assert "PRIVATE TOOL PAYLOAD" not in export.text
    assert export.json()["messages"] == [
        {"role": "user", "text": "Synthetic project question"}, {"role": "assistant", "text": "Synthetic answer"},
    ]
    assert alice.put(path + "/feedback", json={"event": 1, "vote": "up"}).status_code == 404
    assert alice.put(path + "/feedback", json={"event": 2, "vote": "up"}).status_code == 200
    assert alice.patch(path + "/library", json={"archived": True}).status_code == 200
    assert not alice.get("/chat-library").json()
    assert alice.get("/chat-library", params={"archived": True}).json()[0]["id"] == session
    assert not alice.get("/sessions").json()
