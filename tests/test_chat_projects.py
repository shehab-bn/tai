from test_api import client
from test_org_isolation import tenants  # noqa: F401
from test_plans import plan, setup_plan
from tosai.orchestrator import api, state


def test_existing_chat_switches_route_and_persists_notice(tenants, monkeypatch):
    a, _, alice, bob, platform, _ = tenants
    seen = []

    async def finish(session, text, approver, **kwargs):
        seen.append(session.profile)
        state.finish(session.id, {"type": "done", "text": "OK"}, session.org_id)

    monkeypatch.setattr(api.chat_turn, "run", finish)
    sid = alice.post("/sessions", json={}).json()["id"]
    setup_plan(platform, a, monkeypatch)
    url = f"/sessions/{sid}/messages"
    assert bob.post(url, json={"text": "hi", "profile": "route:fast"}).status_code == 404
    assert alice.post(url, json={"text": "hi", "profile": "route:code"}).status_code == 403
    assert alice.post(url, json={"text": "hi", "profile": "route:fast"}).status_code == 202
    assert seen == ["route:fast"]
    assert alice.get("/sessions").json()[0]["profile"] == "route:fast"
    assert alice.get(f"/sessions/{sid}/events").json()["events"][0] == {
        "type": "model_switched", "profile": "route:fast",
    }


def test_cloud_projects_are_owner_scoped(tenants, monkeypatch):
    a, b, alice, bob, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    assert alice.post("/projects", json={"name": "Demo"}).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(tools=["coding"])).status_code == 200
    assert platform.put(f"/admin/orgs/{b}/plan", json={"plan": "starter"}).status_code == 200
    assert alice.get("/projects/folders").status_code == 404
    assert alice.post("/projects", json={"name": "Demo", "root": "/tmp"}).status_code == 403
    project = alice.post("/projects", json={"name": "Demo"}).json()
    assert alice.get("/projects").json() == [project]
    assert bob.get("/projects").json() == []
    body = {"project_id": project["id"], "profile": "route:fast"}
    assert bob.post("/sessions", json=body).status_code == 404
    assert alice.post("/sessions", json=body).status_code == 200
    assert alice.get("/sessions").json()[0]["project_id"] == project["id"]
    assert bob.get("/sessions").json() == []


def test_staff_folder_picker_excludes_symlinks_and_unapproved_paths(tmp_path, monkeypatch):
    root = (tmp_path / "projects").resolve()
    root.mkdir()
    child = root / "app"
    child.mkdir()
    (root / ".ssh").mkdir()
    (root / "data").mkdir()
    (root / "linked").symlink_to(tmp_path.resolve(), target_is_directory=True)
    monkeypatch.setenv("TOSAI_PROJECT_ROOTS", str(root))
    auth = {"Authorization": "Bearer t-op"}
    with client(monkeypatch) as c:
        assert c.get("/projects/folders", headers=auth).json() == [str(root)]
        assert c.get("/projects/folders", params={"path": str(root)}, headers=auth).json() == [str(child)]
        for path in (root.parent, root / "linked", root / "data", root / ".ssh"):
            rejection = c.post("/projects", json={"name": "App", "root": str(path)}, headers=auth)
            assert rejection.status_code == 422
            assert rejection.json()["detail"] == "Folder is outside the allowed project roots"
        resp = c.post("/projects", json={"name": "App", "root": str(child)}, headers=auth)
        assert resp.status_code == 201


def test_code_route_is_seeded_without_overwriting_admin_configuration():
    from contextlib import closing
    from tosai.core.tenancy import connect
    from tosai.orchestrator import model_catalog

    model_catalog.routes()
    with closing(connect()) as con, con:
        con.execute("DELETE FROM ai_routes WHERE name='code'")
    code = next(r for r in model_catalog.routes() if r["name"] == "code")
    assert code["label"] == "Code"
    assert code["steps"][-1]["provider"] == "local"
    model_catalog.save_route("code", model_catalog.Route.model_validate({
        "label": "Custom coding", "enabled": False, "steps": code["steps"],
    }))
    edited = next(r for r in model_catalog.routes() if r["name"] == "code")
    assert edited["label"] == "Custom coding" and not edited["enabled"]


def test_code_route_is_listed_only_for_eligible_plans(tenants, monkeypatch):
    a, _, alice, _, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    assert "route:code" not in {r["profile"] for r in alice.get("/model-routes").json()}
    assert platform.put("/admin/plans/starter", json=plan(routes=["route:code"])).status_code == 200
    assert alice.get("/model-routes").json() == [{"profile": "route:code", "label": "Code"}]
    assert alice.post("/sessions", json={"profile": "route:code"}).status_code == 200
