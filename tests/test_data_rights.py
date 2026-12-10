from contextlib import closing
import time

from tosai.core import audit, tenancy
from tosai.orchestrator import data_rights, state

from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_export_and_idle_retention_stay_scoped(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    path = "/settings/data"
    assert alice.put(path + "/retention", json={"days": 30}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(data_retention=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert alice.put(path + "/retention", json={"days": 30}).status_code == 200
    session = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    active = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    foreign = bob.post("/sessions", json={"profile": PROFILE}).json()["id"]
    state.append(session, {"type": "assistant", "text": "Alice transcript"}, org)
    state.append(foreign, {"type": "user", "text": "Bob private transcript"}, other)
    assert "Bob private" not in alice.get(path + "/export").text
    assert "Alice transcript" in alice.get(path + "/export").text
    assert "Alice transcript" not in bob.get(path + "/export").text
    with closing(tenancy.connect()) as con, con:
        con.execute("UPDATE chat_activity SET last_active=?", (time.time() - 40 * 86400,))
        con.execute("UPDATE api_chats SET busy=1 WHERE id=? AND org_id=?", (active, org))
    data_rights.purge()
    assert alice.get(f"/sessions/{session}/events").status_code == 404
    assert alice.get(f"/sessions/{active}/events").json()["busy"]
    assert bob.get(f"/sessions/{foreign}/events").status_code == 200
    assert any(item["event"] == "chat_retention_deleted" for item in audit.tail(org_id=org))
