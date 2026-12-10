from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tosai.core import tenancy
from tosai.orchestrator import api
from tosai.servers.companion_guard import Workspace

from test_org_isolation import EMAIL, EMAIL_B, PASSWORD, tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_companion_pairs_once_and_is_revoked_by_owner_or_global_stop(tenants, monkeypatch):
    org, other, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(desktop_companion=True)).status_code == 200
    assert platform.put(f"/admin/orgs/{other}/plan", json={"plan": "starter"}).status_code == 200
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    secure = TestClient(api.app, base_url="https://testserver", headers={"X-TosAI": "1"})
    foreign = TestClient(api.app, base_url="https://testserver", headers={"X-TosAI": "1"})
    paired = TestClient(api.app, base_url="https://testserver")
    assert secure.post("/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert foreign.post("/auth/login", json={"email": EMAIL_B, "password": PASSWORD}).status_code == 200
    assert alice.post("/settings/companion/pairs", json={"label": "Laptop"}).status_code == 403
    path = "/settings/companion/pairs"
    expired = secure.post(path, json={"label": "Expired"}).json()["code"]
    with closing(tenancy.connect()) as con, con:
        con.execute("UPDATE companion_pairs SET expires=0 WHERE org_id=?", (org,))
    assert paired.post("/companion/pair", json={"code": expired}).status_code == 401
    code = secure.post(path, json={"label": "Laptop"}).json()["code"]
    result = paired.post("/companion/pair", json={"code": code})
    assert result.status_code == 200, result.text
    data = result.json()
    headers = {"Authorization": "Bearer " + data["token"]}
    assert paired.post("/companion/pair", json={"code": code}).status_code == 401
    assert paired.get("/companion/status", headers=headers).json()["paired"]
    assert paired.get("/me", headers=headers).status_code == 401
    assert foreign.get("/settings/companion").json()["devices"] == []
    assert foreign.delete(f"/settings/companion/{data['device']}").status_code == 404
    assert secure.delete(f"/settings/companion/{data['device']}").status_code == 200
    assert paired.get("/companion/status", headers=headers).status_code == 401
    issued = secure.post(path, json={"label": "Other"}).json()["code"]
    assert platform.put("/admin/companion/stop", json={"stop": True}).status_code == 200
    assert paired.post("/companion/pair", json={"code": issued}).status_code == 401
    assert secure.post(path, json={"label": "Third"}).status_code == 403


def test_companion_guard_blocks_protected_paths_and_replaced_roots(tmp_path):
    root = tmp_path.resolve() / "sample"
    root.mkdir()
    (root / "hello.txt").write_text("hello")
    selected = Workspace(root)
    assert selected.read_text("hello.txt") == "hello"
    for path in (".env", ".github/actions.yml", "../outside.txt", "data/cache.txt", "Library/Chrome/History"):
        with pytest.raises(ValueError):
            selected.read_text(path)
    (root / "link").symlink_to(root / "hello.txt")
    with pytest.raises(OSError):
        selected.read_text("link")
    root.rename(root.parent / "previous")
    root.mkdir()
    (root / "hello.txt").write_text("replacement")
    with pytest.raises(ValueError, match="replacing"):
        selected.read_text("hello.txt")
    with pytest.raises(ValueError):
        Workspace(Path("/"))
