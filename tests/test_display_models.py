from types import SimpleNamespace

from tosai.core import audit
from tosai.orchestrator import agent, display_models

from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan


def test_display_catalog_is_plan_scoped_and_chat_does_not_expose_backend(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    catalog = "/admin/display-models/gpt"
    tiers = [
        {"id": "fast", "label": "Fast", "route": PROFILE, "speed": 2, "requests_per_day": 1, "chat_only": True},
        {"id": "max", "label": "Max", "route": PROFILE, "speed": 3},
    ]
    data = {"label": "Display GPT", "enabled": True, "latest": True, "tiers": tiers}
    assert alice.put(catalog, json=data).status_code == 403
    assert platform.put(catalog, json=data).status_code == 200
    assert alice.get("/model-routes").json() == [{"profile": PROFILE, "label": "Fast"}]
    assert platform.put("/admin/plans/starter", json=plan(display_models=True, requests_per_minute=10)).status_code == 200
    options = alice.get("/model-routes").json()
    assert [option["profile"] for option in options] == ["display:auto", "display:gpt:fast", "display:gpt:max"]
    assert "first-model" not in repr(options) and PROFILE not in repr(options)
    assert all(not option["profile"].startswith("display:") for option in bob.get("/model-routes").json())
    assert bob.post("/sessions", json={"profile": "display:gpt:fast"}).status_code == 403
    assert alice.post("/sessions", json={"profile": PROFILE}).status_code == 403
    assert display_models.resolve(org, display_models.AUTO, code=True).tier.id == "max"
    assert display_models.resolve(other, display_models.AUTO) is None

    async def send(self, session, text, **options):
        assert self.display_choice.tier.id == "fast"
        assert not self.enable_tools
        await self._emit({"type": "assistant", "model": "openai/private-backend-id", "text": "Answer"})
        return "Answer"

    monkeypatch.setattr(agent.Agent, "send", send)
    sid = alice.post("/sessions", json={"profile": "display:auto"}).json()["id"]
    assert alice.post(f"/sessions/{sid}/messages", json={"text": "Hours?"}).status_code == 202
    replies = [row for row in alice.get(f"/sessions/{sid}/events").json()["events"] if row["type"] == "assistant"]
    assert replies == [{"type": "assistant", "text": "Answer", "model": "Display GPT · Fast", "display_model": True}]
    assert "private-backend" not in repr(replies)
    assert alice.post(f"/sessions/{sid}/messages", json={"text": "Again?"}).status_code == 429
    assert any(row["event"] == "display_model_saved" for row in audit.tail())
