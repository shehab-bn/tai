from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from tosai.core import audit, tenancy, users
from tosai.orchestrator import api, identity

PASSWORD = "device-test-password"
BUILD = {"X-TosAI-Platform": "mac", "X-TosAI-App-Build": "2", "X-TosAI": "1"}


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setenv("TOSAI_CLOUD", "1")
    monkeypatch.setattr(identity, "_attempts", identity.defaultdict(identity.deque))
    for name in ("one", "two"):
        org = tenancy.create_org(name)
        users.add_user(f"{name}@example.test", name, "admin", PASSWORD, org_id=org)
    users.add_user("staff@example.test", "Staff", "admin", PASSWORD)
    # Exercise HTTP routes without startup, background probes, or a server.
    return TestClient(api.app, base_url="https://testserver")


def sign_in(client, name="one", headers=BUILD, password=PASSWORD):
    return client.post("/auth/device/login", headers=headers,
                       json={"email": f"{name}@example.test", "password": password})


def bearer(client, name="one"):
    response = sign_in(client, name)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert "set-cookie" not in response.headers
    return {**BUILD, "Authorization": "Bearer " + response.json()["token"]}


def test_device_sessions_are_tenant_scoped_and_cannot_approve(cloud):
    one, two = bearer(cloud), bearer(cloud, "two")
    assert cloud.get("/model-routes", headers=one).status_code == 200
    session = cloud.post("/sessions", json={}, headers=one)
    assert session.status_code == 200
    sid = session.json()["id"]
    assert cloud.get(f"/sessions/{sid}/events", headers=one).status_code == 200
    assert cloud.get("/sessions", headers=two).json() == []
    assert cloud.get(f"/sessions/{sid}/events", headers=two).status_code == 404
    assert cloud.get(f"/sessions/{sid}/stream", headers=two).status_code == 404
    assert cloud.post(f"/sessions/{sid}/messages", json={"text": "hi"}, headers=two).status_code == 404
    assert cloud.get("/approvals", headers=one).status_code == 401
    assert cloud.post("/approvals/test", json={"approve": True}, headers=one).status_code == 401
    assert cloud.get("/admin/orgs", headers=one).status_code == 401
    assert cloud.get("/audit", headers=one).status_code == 401
    raw = one["Authorization"].split()[1]
    assert cloud.get("/approvals", headers={"Cookie": f"tosai_sid={raw}"}).status_code == 401
    with closing(tenancy.connect()) as con:
        hashes = {row[0] for row in con.execute("SELECT sid_hash FROM sessions")}
    assert users._h(raw) in hashes and raw not in hashes


def test_device_revocation_expiry_and_version(cloud, monkeypatch):
    one, another = bearer(cloud), bearer(cloud)
    monkeypatch.setenv("TOSAI_MIN_MAC_BUILD", "3")
    assert sign_in(cloud).status_code == 426
    assert cloud.get("/sessions", headers=one).status_code == 426
    assert cloud.post("/auth/device/logout", headers=one).status_code == 200
    monkeypatch.setenv("TOSAI_MIN_MAC_BUILD", "2")
    assert cloud.get("/sessions", headers=one).status_code == 401
    assert cloud.get("/sessions", headers=another).status_code == 200
    orgs = {org["name"]: org["id"] for org in tenancy.list_orgs()}
    records = audit.tail(org_id=orgs["one"])
    assert [record["event"] for record in records] == ["device_login", "device_login", "device_logout"]
    assert one["Authorization"].split()[1] not in str(records)
    assert not audit.tail(org_id=orgs["two"])
    with closing(tenancy.connect()) as con, con:
        con.execute("UPDATE sessions SET expires=0")
    assert cloud.get("/sessions", headers=another).status_code == 401
    fresh = bearer(cloud)
    org_id = orgs["one"]
    users.set_password("one@example.test", "new-device-password", org_id=org_id)
    assert cloud.get("/sessions", headers=fresh).status_code == 401


def test_device_login_reuses_password_security_and_requires_cloud_tls(cloud, monkeypatch):
    assert sign_in(TestClient(api.app)).status_code == 403
    assert sign_in(cloud, headers={"X-TosAI": "1"}).status_code == 400
    assert sign_in(cloud, "staff").json() == {"detail": "Wrong email or password."}
    for _ in range(users.MAX_FAILS):
        assert sign_in(cloud, password="incorrect").status_code == 401
    assert "Too many failed attempts" in sign_in(cloud).json()["detail"]
    monkeypatch.setenv("TOSAI_CLOUD", "0")
    assert sign_in(cloud).status_code == 404


def test_device_chat_round_trip_and_stream_rechecks_revocation(cloud, monkeypatch):
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from tosai.orchestrator import chat_turn, event_stream, state

    async def reply(session, text, approver, *, enable_tools, code_mode):
        assert not enable_tools
        event = {"type": "assistant", "text": text.upper()}
        state.finish(session.id, event, session.org_id)

    def stream(sid, after, authorize, org_id):
        authorize()
        users.logout(headers["Authorization"].split()[1])
        with pytest.raises(HTTPException) as error:
            authorize()
        assert error.value.status_code == 401
        return JSONResponse(state.events(sid, after, org_id))

    monkeypatch.setattr(chat_turn, "run", reply)
    monkeypatch.setattr(event_stream, "response", stream)
    headers = bearer(cloud)
    sid = cloud.post("/sessions", json={}, headers=headers).json()["id"]
    assert cloud.post(f"/sessions/{sid}/messages", json={"text": "hello"}, headers=headers).status_code == 202
    result = cloud.get(f"/sessions/{sid}/stream", headers=headers)
    assert result.json()["events"] == [
        {"type": "user", "text": "hello"},
        {"type": "assistant", "text": "HELLO"},
    ]
    assert cloud.get(f"/sessions/{sid}/events", headers=headers).status_code == 401


def test_device_writes_require_header_and_login_errors_redact_password(cloud):
    headers = bearer(cloud)
    del headers["X-TosAI"]
    assert sign_in(cloud, headers=headers).status_code == 403
    assert cloud.post("/sessions", headers=headers, json={}).status_code == 403
    assert cloud.post("/auth/device/logout", headers=headers).status_code == 403
    assert cloud.get("/sessions", headers=headers).status_code == 200

    response = cloud.post("/auth/device/login", headers=BUILD,
                          json={"email": [], "password": {"invalid": PASSWORD}})
    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_android_build_policy_is_independent_of_mac(cloud, monkeypatch):
    monkeypatch.setenv("TOSAI_MIN_ANDROID_BUILD", "3")
    android = {**BUILD, "X-TosAI-Platform": "android"}
    assert sign_in(cloud, headers=android).status_code == 426
    android["X-TosAI-App-Build"] = "3"
    response = sign_in(cloud, headers=android)
    assert response.status_code == 200
    android["Authorization"] = "Bearer " + response.json()["token"]
    assert cloud.get("/sessions", headers=android).status_code == 200
    assert sign_in(cloud).status_code == 200


def test_disabling_account_revokes_only_its_device_tokens(cloud):
    one, two = bearer(cloud), bearer(cloud, "two")
    org_id = next(org["id"] for org in tenancy.list_orgs() if org["name"] == "one")
    users.add_user("backup@example.test", "Backup", "admin", PASSWORD, org_id=org_id)
    users.set_disabled("one@example.test", True, org_id=org_id)
    users.set_disabled("one@example.test", False, org_id=org_id)
    assert cloud.get("/sessions", headers=one).status_code == 401
    assert cloud.get("/sessions", headers=two).status_code == 200


def test_device_token_cannot_be_used_over_plain_http(cloud):
    headers = bearer(cloud)
    insecure = TestClient(api.app, base_url="http://testserver")
    assert insecure.get("/sessions", headers=headers).status_code == 403
    assert insecure.post("/auth/device/logout", headers=headers).status_code == 403
    assert cloud.get("/sessions", headers=headers).status_code == 200
