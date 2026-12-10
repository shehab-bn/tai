from contextlib import closing

from fastapi.testclient import TestClient

from tosai.core import audit
from tosai.orchestrator import api
from test_org_isolation import PASSWORD, tenants  # noqa: F401
from test_plans import plan, setup_plan

PATH = "/client/servers"
SERVER = {"name": "Synthetic", "host": "8.8.8.8", "port": 22,
          "username": "diagnostic", "authorized": True}


def enable_servers(tenants, monkeypatch):
    a, b, _, _, platform, _ = tenants
    setup_plan(platform, a, monkeypatch)
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    assert platform.put("/admin/plans/servers", json=plan(max_servers=1, tools=["own-server"])).status_code == 200
    for org in (a, b):
        assert platform.put(f"/admin/orgs/{org}/plan", json={"plan": "servers"}).status_code == 200


def test_server_registration_isolation(tenants, monkeypatch):
    a, b, alice, bob, platform, staff = tenants
    assert alice.get(PATH).status_code == 403
    enable_servers(tenants, monkeypatch)
    assert alice.get("/me").json()["client_servers"] is True
    for client in (staff, platform):
        assert client.get(PATH).status_code == 403
        assert client.post(PATH, json=SERVER).status_code == 403
    assert alice.post(PATH, json=SERVER, headers={"X-TosAI": "0"}).status_code == 403
    for fields in ({"authorized": False}, {"host": "127.0.0.1"}, {"host": "example.invalid"},
                   {"username": "-option"}, {"org_id": b}):
        assert alice.post(PATH, json={**SERVER, **fields}).status_code == 422
    response = alice.post(PATH, json=SERVER)
    assert response.status_code == 201
    server = response.json()
    url = f"{PATH}/{server['id']}"
    assert alice.get(PATH).json() == [server]
    assert alice.post(PATH, json={**SERVER, "port": 2222}).status_code == 409
    assert bob.get(PATH).json() == []
    assert bob.delete(url).status_code == 404
    with closing(TestClient(api.app, headers={"X-TosAI": "1"})) as viewer:
        assert viewer.get(PATH).status_code == 401
        assert viewer.post("/auth/login", json={"email": "only-b@example.com", "password": PASSWORD}).status_code == 200
        assert viewer.get(PATH).json() == []
        assert viewer.post(PATH, json=SERVER).status_code == 403
        assert viewer.delete(url).status_code == 403
    assert alice.delete(url).status_code == 200
    assert alice.get(PATH).json() == []
    assert [row["event"] for row in audit.tail(org_id=a) if row["event"].startswith("client_server_")] == [
        "client_server_added", "client_server_removed",
    ]
    assert all(not row["event"].startswith("client_server_") for row in audit.tail(org_id=b))


def test_restart_allowlist_is_scoped_and_admin_managed(tenants, monkeypatch):
    _, _, alice, bob, _, _ = tenants
    enable_servers(tenants, monkeypatch)
    server = alice.post(PATH, json=SERVER).json()["id"]
    url = f"{PATH}/{server}/restart-services"
    assert alice.get(url).json() == {"services": []}
    for service in ("--help.service", "a*.service", "a;id.service", "a.service\n"):
        assert alice.put(url, json={"services": [service]}).status_code == 422
    allowed = {"services": ["nginx.service"]}
    assert bob.get(url).status_code == 404
    assert bob.put(url, json=allowed).status_code == 404
    assert alice.put(url, json=allowed, headers={"X-TosAI": "0"}).status_code == 403
    assert alice.put(url, json=allowed).json() == allowed
    assert alice.get(url).json() == allowed
    assert alice.put(url, json={"services": []}).json() == {"services": []}
    assert alice.delete(f"{PATH}/{server}").status_code == 200
    assert alice.get(url).status_code == 404
