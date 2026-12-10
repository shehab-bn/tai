from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from litellm.types.utils import ModelResponseStream

from tosai.core import audit, plans, tenancy
from tosai.orchestrator import api, model_usage, router, state
from test_model_catalog import PROFILE, PROVIDER, ROUTE, provider, route
from test_org_isolation import PASSWORD, tenants  # noqa: F401


def plan(**overrides):
    return {
        "label": "Starter", "routes": [PROFILE], "monthly_tokens": 100,
        "requests_per_minute": 1, "max_chat_chars": 12, "max_users": 1,
        "max_servers": 0, "tools": [], "max_workspaces": 3,
        "server_concurrency": 1, "server_commands_per_hour": 20,
        "server_timeout_seconds": 10, "server_output_bytes": 65536,
        "workspace_bytes": 2 * 1024 * 1024, "workspace_idle_days": 7, "workspace_concurrency": 1, **overrides,
    }


def setup_plan(platform, org, monkeypatch):
    monkeypatch.setenv("TOSAI_PROVIDER_MASTER_KEY", Fernet.generate_key().decode())
    assert platform.put(PROVIDER, json=provider()).status_code == 200
    assert platform.put(ROUTE, json=route()).status_code == 200
    assert platform.put("/admin/plans/starter", json=plan()).status_code == 200
    assert platform.put(f"/admin/orgs/{org}/plan", json={"plan": "starter"}).status_code == 200


def test_platform_plan_and_usage_permissions(tenants, monkeypatch):
    a, b, alice, bob, platform, staff = tenants
    setup_plan(platform, a, monkeypatch)
    for client in (alice, bob, staff, TestClient(api.app)):
        for method, url, body in [
            ("GET", "/admin/plans", None), ("GET", "/admin/usage", None),
            ("PUT", "/admin/plans/starter", plan()),
            ("PUT", f"/admin/orgs/{b}/plan", {"plan": "starter"}),
        ]:
            assert client.request(method, url, json=body).status_code in (401, 403)
    assert platform.put(f"/admin/orgs/{b}/plan", headers={"X-TosAI": "0"},
                        json={"plan": "starter"}).status_code == 403
    assert platform.put("/admin/plans/bad", json=plan(routes=["default"])).status_code == 422
    assert platform.put("/admin/orgs/1/plan", json={"plan": "starter"}).status_code == 404
    stored = {**plan(), **plans.DEFAULT_ATTACHMENT_LIMITS.model_dump(),
              "data_analysis": False, "analysis_runs_per_day": 5, "analysis_seconds": 30,
              "deep_research": False, "research_runs_per_day": 3, "research_searches": 2, "research_pages": 5,
              "research_seconds": 60, "research_tokens": 2500, "brain_knowledge": False, "display_models": False, "live_turn_progress": False, "account_security": False, "chat_library": False, "answer_style": False, "prompt_library": False, "localization": False, "data_retention": False, "client_api": False, "support_reports": False, "pwa_install": False, "content_moderation": False, "skills": False, "plugin_bundles": False, "desktop_companion": False, "companion_devices_limit": 5, "plugins_limit": 8, "skills_limit": 20, "skill_loads_per_day": 30, "client_api_daily": 1000, "saved_prompts_limit": 30, "display_auto_only": False, "brain_prompt_tokens": 2048, "brain_faq_route": None, "approved_connectors": False, "connector_calls_per_day": 30, "image_generation": False, "generated_images_per_day": 5, "image_cost_micros": 0, "text_to_speech": False, "spoken_answers_per_day": 20, "speech_to_text": False, "transcriptions_per_day": 20, "scheduled_tasks": False, "max_schedules": 3, "live_project_checks": False, "live_project_checks_per_day": 30, "chat_sharing": False, "share_links": 5, "share_views_per_day": 100, "artifacts": False, "artifact_versions": 30, "custom_instructions": False, "chat_memory": False, "memory_per_user": 20, "memory_per_org": 100, "web_tools": False, "web_searches_per_day": 20, "web_pages_per_day": 20}
    assert platform.get("/admin/plans").json() == [{"name": "starter", **stored}]
    records = audit.tail()
    expected = stored.copy()
    expected["monthly_budget"] = expected.pop("monthly_tokens")
    expected["attachment_memory_budget"] = expected.pop("attachment_memory_tokens")
    expected["research_budget"] = expected.pop("research_tokens")
    expected["brain_prompt_budget"] = expected.pop("brain_prompt_tokens")
    assert any(record["event"] == "plan_saved" and record["after"] == expected for record in records)
    assert any(record["event"] == "org_plan_assigned" and record["client_org_id"] == a for record in records)
    assert audit.verify()[0]


def test_quotas_and_usage_are_scoped_to_the_org(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants

    async def finish(session, text, approver, *, enable_tools, code_mode):
        state.finish(session.id, {"type": "done", "text": "OK"}, session.org_id)

    monkeypatch.setattr(api.chat_turn, "run", finish)
    old = alice.post("/sessions", json={}).json()["id"]
    setup_plan(platform, a, monkeypatch)
    assert alice.get("/model-routes").json() == [{"profile": PROFILE, "label": "Fast"}]
    assert alice.post("/sessions", json={}).status_code == 403
    assert alice.post(f"/sessions/{old}/messages", json={"text": "hello"}).status_code == 429
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    send = f"/sessions/{sid}/messages"
    assert alice.post(send, json={"text": "x" * 13}).status_code == 429
    assert alice.post(send, json={"text": "hello"}).status_code == 202
    assert "request limit" in alice.post(send, json={"text": "ok"}).json()["detail"]
    assert "length limit" in alice.post(send, json={"text": "world!"}).json()["detail"]

    account = {"email": "new@example.com", "role": "viewer", "name": "New", "password": PASSWORD}
    assert "user limit" in alice.post("/users", json=account).json()["detail"]
    assert bob.post("/users", json=account).status_code == 201

    attempts = [{"provider": "demo", "input_tokens": 90, "output_tokens": None,
                 "estimated_output_tokens": 10, "cost": None}]
    model_usage.record((a, "admin@example.com"), PROFILE, time.monotonic(), attempts, 0)
    result = alice.post(send, json={"text": "ok"})
    assert result.status_code == 429 and "monthly token budget" in result.json()["detail"]
    assert bob.post("/sessions", json={}).status_code == 200
    assert bob.post(send, json={"text": "hello"}).status_code == 404
    usage = platform.get("/admin/usage").json()
    assert usage["rows"] == [{"org_id": a, "route": PROFILE, "provider": "demo",
                              "day": time.strftime("%Y-%m-%d", time.gmtime()),
                              "input_tokens": 90, "output_tokens": 10, "cost": None}]
    assert next(org for org in usage["orgs"] if org["id"] == b)["budget"] is None

    with closing(tenancy.connect()) as con, con:
        con.execute("UPDATE ai_usage SET created = 0 WHERE org_id = ?", (a,))
        con.execute("UPDATE quota_requests SET created = 0 WHERE org_id = ?", (a,))
    assert alice.post(send, json={"text": "ok"}).status_code == 202


def test_estimated_usage_stops_next_provider_call(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(
        monthly_tokens=1, requests_per_minute=10, max_chat_chars=1000,
    )).status_code == 200
    calls = []

    async def completion(**kwargs):
        calls.append(kwargs["model"])

        async def chunks():
            yield ModelResponseStream(
                id="quota", model=kwargs["model"],
                choices=[{"delta": {"content": "OK"}, "index": 0, "finish_reason": "stop"}],
            )
        return chunks()

    monkeypatch.setattr(router.litellm, "acompletion", completion)

    def send_and_wait(client, sid):
        assert client.post(f"/sessions/{sid}/messages", json={"text": "hello"}).status_code == 202
        for _ in range(100):
            batch = client.get(f"/sessions/{sid}/events").json()
            if not batch["busy"]:
                assert batch["events"][-1] == {"type": "done", "text": "OK"}
                return
            time.sleep(0.01)
        pytest.fail("Chat turn did not finish")

    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    send_and_wait(alice, sid)
    blocked = alice.post(f"/sessions/{sid}/messages", json={"text": "again"})
    assert blocked.status_code == 429
    assert "monthly token budget" in blocked.json()["detail"]
    assert len(calls) == 1
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).status_code == 200
    send_and_wait(bob, bob.post("/sessions", json={"profile": PROFILE}).json()["id"])
    assert len(calls) == 2
    rows = platform.get("/admin/usage").json()["rows"]
    assert {row["org_id"] for row in rows} == {a, b}
    assert all(row["input_tokens"] > 0 and row["output_tokens"] == 1 for row in rows)


def test_planned_org_admits_only_one_concurrent_turn(tenants, monkeypatch):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    sessions = [alice.post("/sessions", json={"profile": PROFILE}).json()["id"] for _ in range(2)]
    barrier = Barrier(2)

    def start(sid):
        barrier.wait(timeout=5)
        try:
            return state.start(sid, "hello", org)
        except plans.QuotaExceeded as exc:
            assert "response in progress" in str(exc)
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(start, sessions)) == [False, True]
    with closing(tenancy.connect()) as con:
        assert con.execute("SELECT COUNT(*) FROM quota_requests WHERE org_id = ?", (org,)).fetchone() == (1,)


def test_web_quota_defaults_and_org_isolation(tenants, monkeypatch):
    from tosai.core import web_quota

    a, b, _, _, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    with pytest.raises(plans.QuotaExceeded, match="disabled"):
        web_quota.admit(a, "search")

    assert platform.put("/admin/plans/starter", json=plan(
        web_tools=True, web_searches_per_day=1, web_pages_per_day=1,
    )).status_code == 200
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).status_code == 200
    barrier = Barrier(2)

    def search():
        barrier.wait()
        try:
            web_quota.admit(a, "search")
        except plans.QuotaExceeded as exc:
            assert str(exc) == "Daily web search limit reached."
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _: search(), range(2))) == [False, True]
    web_quota.admit(a, "page")
    with pytest.raises(plans.QuotaExceeded, match="page limit reached"):
        web_quota.admit(a, "page")
    web_quota.admit(b, "search")
