import asyncio

import pytest
from unittest.mock import AsyncMock

from tosai.orchestrator import router, state, turn_stop
from tosai.orchestrator.agent import Session

from test_model_catalog import PROVIDER, ROUTE, provider, route
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


@pytest.mark.asyncio
async def test_revoked_provider_credential_invalidates_a_cached_route(tenants, monkeypatch):
    org, _, _, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    key_route = f"{PROVIDER}/keys"
    response = platform.post(key_route, json={"label": "Synthetic", "api_key": "synthetic-pool-key"})
    assert response.status_code == 201
    entry, = router.model_catalog.route_entries("fast", tools=False)
    key_id = response.json()[0]["id"]
    assert platform.delete(f"{key_route}/{key_id}").status_code == 200
    provider_mock = AsyncMock(side_effect=AssertionError("Revoked credentials cannot be used."))
    monkeypatch.setattr(router.litellm, "acompletion", provider_mock)
    with pytest.raises(router.fallback.RouteUnavailable):
        await router.managed_complete([entry], [], [], PROFILE)
    provider_mock.assert_not_awaited()


def test_legacy_model_identifiers_are_filtered_for_non_platform_users(tenants, monkeypatch):
    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    state.append(sid, {"type": "assistant", "text": "Synthetic answer", "model": "provider/internal-backend"}, org)
    batch = alice.get(f"/sessions/{sid}/events").json()
    assert batch["events"][0]["model"] == "TosAI"


@pytest.mark.asyncio
async def test_suspension_releases_turn_cancelled_before_start():
    session = Session(user="synthetic-admin")
    state.create(session)
    assert state.start(session.id, "Draft")
    run = AsyncMock(side_effect=AssertionError("Turn must be cancelled before startup."))
    task = turn_stop.start(session.org_id, session.id, run())
    turn_stop.cancel_organization(session.org_id)
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)
    run.assert_not_awaited()
    events = state.events(session.id, 0, session.org_id)
    assert not events["busy"]
    assert events["events"][-1] == {"type": "error", "text": "Organization access is suspended."}


def test_required_mfa_blocks_existing_unenrolled_admin_sessions_and_legacy_bearer(tenants, monkeypatch):
    _, _, alice, _, _, staff = tenants
    assert alice.get("/me").status_code == 200
    assert staff.get("/me", headers={"Authorization": "Bearer legacy"}).status_code == 200
    monkeypatch.setenv("TOSAI_REQUIRE_PRIVILEGED_MFA", "1")
    assert alice.get("/me").status_code == 401
    assert staff.get("/me", headers={"Authorization": "Bearer legacy"}).status_code == 401


@pytest.mark.asyncio
async def test_paid_pause_is_checked_by_disconnected_search_adapters(tenants):
    from unittest.mock import Mock

    from tosai.core import spend
    from tosai.orchestrator import gemini_search, web_search

    _, _, _, _, platform, _ = tenants
    assert platform.put("/admin/spend", json={"paused": True}).status_code == 200
    provider = Mock()
    for search in (web_search.BraveSearch(provider), gemini_search.GeminiSearch(provider)):
        with pytest.raises(spend.SpendDenied, match="paused"):
            search.search("synthetic query")
    provider.assert_not_called()


@pytest.mark.asyncio
async def test_paid_client_api_refuses_an_admitted_candidate_if_spend_caps_are_removed(tenants, monkeypatch):
    org, _, _, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    from tosai.core import spend

    entry, = router.model_catalog.route_entries("fast", tools=False)
    assert platform.put(f"/admin/spend/{org}", json={"monthly": None, "daily": None}).status_code == 200
    provider_mock = AsyncMock(side_effect=AssertionError("Do not dispatch without both spending caps."))
    monkeypatch.setattr(router.litellm, "acompletion", provider_mock)
    with pytest.raises(spend.SpendDenied, match="limits are unavailable"):
        await router.managed_complete([entry], [], [], PROFILE, identity=(org, "client"), require_spend_caps=True)
    provider_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_provider_errors_cannot_publish_secret_or_backend_metadata(monkeypatch, caplog):
    provider = AsyncMock(side_effect=RuntimeError("synthetic private credential"))
    monkeypatch.setattr(router.litellm, "acompletion", provider)
    with pytest.raises(router.fallback.RouteUnavailable) as failure:
        await router._complete_chain([], [], "default", [{"model": "openai/private-backend"}])
    assert "private credential" not in caplog.text
    assert "private-backend" not in caplog.text
    assert "private credential" not in str(failure.value)
