from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_pwa_install_is_disabled_by_default_and_scoped_to_eligible_plan(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert "pwa_install" not in alice.get("/me").json()
    assert platform.put("/admin/plans/starter", json=plan(pwa_install=True)).status_code == 200
    assert alice.get("/me").json()["pwa_install"]
    assert "pwa_install" not in bob.get("/me").json()
