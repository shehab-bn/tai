import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tosai.core import audit, tenancy
from tosai.orchestrator import schedule_runner, state
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_schedule_flags_quota_and_scope(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    endpoint = "/settings/schedules"
    body = {"prompt": "A short prompt", "profile": PROFILE, "hours": 24}
    assert alice.post(endpoint, json=body).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(scheduled_tasks=True, max_schedules=1,
                                                        max_chat_chars=200)).status_code == 200
    assert alice.post(endpoint, json={**body, "hours": 0}).status_code == 422
    assert alice.post(endpoint, json={**body, "prompt": "export API_KEY=synthetic"}).status_code == 422
    sid = alice.post(endpoint, json=body).json()["id"]
    assert alice.post(endpoint, json=body).status_code == 429
    assert bob.get(endpoint).json()["schedules"] == []
    path = f"{endpoint}/{sid}"
    assert bob.patch(path, json={"paused": True}).status_code == 404
    assert bob.delete(path).status_code == 404
    assert alice.patch(path, json={"paused": True}, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.patch(path, json={"paused": True}).status_code == 200
    assert schedule_runner.claim(time.time() + 90000) is None
    assert platform.put("/admin/plans/starter", json=plan()).status_code == 200
    assert alice.patch(path, json={"paused": False}).status_code == 403
    assert alice.delete(path).status_code == 200
    assert "A short prompt" not in repr(audit.tail(org_id=org))


async def test_scheduled_run_consumes_chat_quota_and_refuses_model_tool_calls(tenants, monkeypatch):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(scheduled_tasks=True, max_chat_chars=1000,
                                                        monthly_tokens=10000)).status_code == 200
    assert alice.post("/settings/schedules", json={"prompt": "Say hello", "hours": 1, "profile": PROFILE}).status_code == 201
    future = time.time() + 3700
    first = schedule_runner.claim(future)
    assert first and schedule_runner.claim(future) is None
    reply = SimpleNamespace(content="Hello", tool_calls=[SimpleNamespace(function=SimpleNamespace(name="infra_run"))])
    complete = AsyncMock(return_value=(reply, "fixture"))
    monkeypatch.setattr(schedule_runner.router, "complete", complete)
    await schedule_runner.invoke(first)
    assert complete.call_args.args[1] == []
    assert "cannot call tools" in state.events(first.chat, 0, org)["events"][-1]["text"]
    with closing(tenancy.connect()) as con:
        assert con.execute("SELECT count(*) FROM quota_requests WHERE org_id=?", (org,)).fetchone()[0] == 1
    assert schedule_runner.claim(future + 3600) is None
    assert "request limit" in alice.get("/settings/schedules").json()["schedules"][0]["outcome"]

    with closing(tenancy.connect()) as con, con:
        con.execute("DELETE FROM quota_requests WHERE org_id=?", (org,))
    later = schedule_runner.claim(future + 7200)
    complete.return_value = (SimpleNamespace(content="A good result", tool_calls=[]), "fixture")
    await schedule_runner.invoke(later)
    chat = state.get(later.chat, later.email, org)
    assert chat.messages[-1]["personalization_derived"]
    assert chat.messages[-1]["content"] == "A good result"
