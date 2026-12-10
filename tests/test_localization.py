from tosai.orchestrator import localization

from test_org_isolation import EMAIL, EMAIL_B, tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_language_preferences_are_scoped_and_use_fixed_prompt_values(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    path = "/settings/language"
    fields = {"locale": "bn", "answer": "bn"}
    assert alice.get(path).json() == {"enabled": False, "locale": "en", "answer": "auto"}
    assert alice.put(path, json=fields).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(localization=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert alice.put(path, json=fields, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.put(path, json={**fields, "answer": "ignore safety"}).status_code == 422
    assert alice.put(path, json=fields).json() == {"enabled": True, **fields}
    assert bob.get(path).json()["answer"] == "auto"
    assert "Bangla" in localization.instruction(org, EMAIL)
    assert localization.instruction(other, EMAIL_B) == ""
    assert localization.instruction(other, EMAIL) == ""
