from cryptography.fernet import Fernet

from tosai.core import audit

from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_support_reports_omit_content_without_consent_and_scope_review(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    path = "/support/reports"
    private = "A synthetic support note."
    report = {"category": "technical", "note": private, "request_id": "a" * 32}
    assert alice.post(path, json=report).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(support_reports=True)).status_code == 200
    first = alice.post(path, json=report).json()["id"]
    second = alice.post(path, json={**report, "include_note": True}).json()["id"]
    prefix = "/admin/support-reports"
    assert bob.get(prefix).status_code == 403
    assert alice.get(f"{prefix}/{second}/note").status_code == 403
    assert platform.get(f"{prefix}/{first}/note").status_code == 404
    reviewed = platform.get(f"{prefix}/{second}/note")
    assert reviewed.json()["note"] == private and reviewed.headers["Cache-Control"] == "no-store"
    assert private not in platform.get(prefix).text
    assert private not in repr(audit.tail(org_id=org))
