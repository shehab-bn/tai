import json

from tosai.core import audit
from tosai.orchestrator import memory, state
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_memory_requires_confirmation_and_enforces_scope_and_cap(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    who = alice.get("/me").json()["user"]
    chat = state.get(sid, who, org)
    arg = json.dumps({"text": "Prefers clear diagrams"})
    assert memory.propose(chat, arg) is None
    assert platform.put("/admin/plans/starter", json=plan(chat_memory=True, memory_per_org=1,
                                                        memory_per_user=1)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert memory.propose(chat, json.dumps({"text": "export API_KEY=synthetic"})) is None
    first = memory.propose(chat, arg)["proposal"]
    second = memory.propose(chat, arg)["proposal"]
    url = f"/sessions/{sid}/memory-proposals/{first}"
    assert alice.get("/settings/memory").json()["items"] == []
    assert alice.get(url).json() == {"text": "Prefers clear diagrams"}
    assert bob.get(url).status_code == 404
    assert bob.post(url, json={"save": True}).status_code == 404
    assert alice.post(url, json={"save": True}).json() == {"saved": True}
    assert alice.post(url, json={"save": True}).status_code == 404
    assert alice.post(f"/sessions/{sid}/memory-proposals/{second}", json={"save": True}).status_code == 429
    assert alice.post(f"/sessions/{sid}/memory-proposals/{second}", json={"save": False}).status_code == 200
    assert bob.get("/settings/memory").json()["items"] == []
    assert bob.delete(f"/settings/memory/{first}").status_code == 404
    assert "BEGIN UNTRUSTED MEMORY" in memory.prompt(org, who, memory.plans.current(org))
    assert "Prefers clear diagrams" not in repr(audit.tail(org_id=org))
    assert alice.put(f"/settings/memory/{first}", json={"text": "Prefers concise replies"}).status_code == 200
    assert alice.delete(f"/settings/memory/{first}").status_code == 200
    assert not memory.prompt(org, who, memory.plans.current(org))


def test_export_and_forget_keep_account_boundaries_after_plan_revocation(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(chat_memory=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200

    def make(client, target, text):
        sid = client.post("/sessions", json={"profile": PROFILE}).json()["id"]
        chat = state.get(sid, client.get("/me").json()["user"], target)
        proposal = memory.propose(chat, json.dumps({"text": text}))["proposal"]
        url = f"/sessions/{sid}/memory-proposals/{proposal}"
        assert client.post(url, json={"save": True}).status_code == 200
        pending = memory.propose(chat, json.dumps({"text": "Pending synthetic memory"}))["proposal"]
        return proposal, f"/sessions/{sid}/memory-proposals/{pending}"

    ours, pending = make(alice, org, "Alice's drawing preference")
    theirs, _ = make(bob, other, "Bob's drawing preference")
    assert platform.put("/admin/plans/starter", json=plan()).status_code == 200
    export = "/settings/memory/export"
    response = alice.get(export)
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [{"id": ours, "text": "Alice's drawing preference"}]
    assert alice.delete("/settings/memory", headers={"X-TosAI": "0"}).status_code == 403
    assert alice.delete("/settings/memory").json() == {"deleted": 2}
    assert alice.get(export).json() == []
    assert alice.post(pending, json={"save": True}).status_code == 404
    assert bob.get(export).json() == [{"id": theirs, "text": "Bob's drawing preference"}]
    assert [row["count"] for row in audit.tail(org_id=org) if row["event"] == "memory_forgotten"] == [2]
