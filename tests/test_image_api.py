from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cryptography.fernet import Fernet

from tosai.core import audit
from tosai.orchestrator import attachment_content, paid_media, workspace_runner
from test_org_isolation import tenants  # noqa: F401
from test_plans import PROFILE, plan, setup_plan

SIGNATURE = bytes.fromhex("89504e470d0a1a0a")


def test_generated_image_uses_screening_and_scoped_attachment_storage(tenants, monkeypatch):
    org, other, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_ATTACHMENT_MASTER_KEY", Fernet.generate_key().decode())
    sid = alice.post("/sessions", json={"profile": PROFILE}).json()["id"]
    path = f"/sessions/{sid}/generated-image"
    raw = SIGNATURE + b"fixture-provider-bytes"
    clean = SIGNATURE + b"fixture-reencoded-bytes"
    image = AsyncMock(return_value=raw)
    prepare = Mock(return_value=(clean, "", "image/png"))
    monkeypatch.setattr(paid_media, "adapter", SimpleNamespace(image=image))
    monkeypatch.setattr(attachment_content, "prepare", prepare)
    monkeypatch.setattr(workspace_runner, "configuration", lambda: ("local", "synthetic", "runc"))
    assert alice.post(path, json={"prompt": "Draw a lamp"}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(image_generation=True,
                        generated_images_per_day=1, image_cost_micros=50000)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    assert bob.post(path, json={"prompt": "Draw a lamp"}).status_code == 404
    assert alice.post(path, json={"prompt": "export API_KEY=synthetic"}).status_code == 422
    response = alice.post(path, json={"prompt": "Draw a lamp"})
    assert response.status_code == 201
    item = response.json()
    assert item["generated"] and item["mime"] == "image/png"
    prepare.assert_called_once_with(raw, "PNG", image.call_args.args[1], org)
    image.assert_awaited_once()
    endpoint = f"/sessions/{sid}/attachments"
    assert alice.get(endpoint, params={"ids": item["id"]}).json()[0]["generated"]
    assert alice.get(f"{endpoint}/{item['id']}").content == clean
    assert bob.get(f"{endpoint}/{item['id']}").status_code == 404
    events = alice.get(f"/sessions/{sid}/events").json()["events"]
    assert {"type": "image_generated", "attachment_ids": [item["id"]]} in events
    assert alice.post(path, json={"prompt": "Draw another lamp"}).status_code == 429
    assert platform.get("/admin/image-costs").json() == [{"org_id": org, "estimated_micros": 50000, "images": 1}]
    assert "Draw a lamp" not in repr(audit.tail(org_id=org))
