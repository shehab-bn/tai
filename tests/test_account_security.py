import base64
from contextlib import closing
import time

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from tosai.core import account_mfa, audit, users
from tosai.orchestrator import api, password_recovery

from test_org_isolation import EMAIL, PASSWORD, tenants  # noqa: F401
from test_plans import plan, setup_plan


def test_mfa_enrollment_code_replay_and_session_revocation(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    monkeypatch.setenv("TOSAI_AUTH_MASTER_KEY", Fernet.generate_key().decode())
    path = "/settings/security"
    form = {"password": PASSWORD}
    assert alice.post(path + "/mfa/start", json=form).status_code == 403
    assert platform.put("/admin/plans/starter", json=plan(account_security=True)).status_code == 200
    other = TestClient(api.app, headers={"X-TosAI": "1"})
    login = {"email": EMAIL, "password": PASSWORD}
    assert other.post("/auth/login", json=login).status_code == 200
    assert alice.post(path + "/mfa/start", json=form, headers={"X-TosAI": "0"}).status_code == 403
    opened = alice.post(path + "/mfa/start", json=form)
    seed = opened.json()["seed"]
    assert opened.headers["Cache-Control"] == "no-store"
    value = account_mfa.otp(base64.b32decode(seed), int(time.time() // 30))
    confirmed = alice.post(path + "/mfa/confirm", json={**form, "otp": value})
    assert confirmed.status_code == 200, confirmed.text
    recovery = confirmed.json()["recovery_codes"][0]
    assert other.get("/me").status_code == 401
    assert bob.get("/me").status_code == 200
    assert len(bob.get(path).json()["sessions"]) == 1
    assert alice.get(path).json()["mfa"]
    assert seed not in repr(audit.tail(org_id=org)) and recovery not in repr(audit.tail(org_id=org))
    assert other.post("/auth/login", json=login).status_code == 401
    assert other.post("/auth/login", json={**login, "otp": value}).status_code == 401
    assert other.post("/auth/login", json={**login, "otp": recovery}).status_code == 200
    assert other.post("/auth/login", json={**login, "otp": recovery}).status_code == 401
    assert alice.post(path + "/revoke-other-sessions").json() == {"revoked": 1}
    assert other.get("/me").status_code == 401


def test_password_recovery_is_hashed_single_use_and_revokes_sessions(tenants, monkeypatch):
    org, _, alice, bob, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(account_security=True)).status_code == 200
    sent = []
    monkeypatch.setitem(api.app.dependency_overrides, password_recovery.mail_sender,
                        lambda: lambda *args: sent.append(args))
    path = "/auth/recovery"
    assert alice.post(path, json={"email": "unknown@example.com"}).json() == {"accepted": True}
    assert not sent
    response = alice.post(path, json={"email": EMAIL})
    assert response.json() == {"accepted": True}
    recipient_org, recipient, token = sent[0]
    assert (recipient_org, recipient) == (org, EMAIL) and token not in response.text
    with closing(users._db()) as con:
        assert token not in con.execute("SELECT digest FROM account_recovery").fetchone()[0]
    body = {"code": token, "password": "synthetic changed password"}
    assert alice.post(path + "/complete", json=body).json() == {"reset": True}
    assert alice.get("/me").status_code == 401 and bob.get("/me").status_code == 200
    assert alice.post(path + "/complete", json=body).status_code == 422
    assert token not in repr(audit.tail(org_id=org))


def test_settings_status_reads_during_pending_write(tenants, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from starlette.requests import Request
    from tosai.core import plans
    from tosai.orchestrator import account_security, identity

    org, _, alice, _, platform, _ = tenants
    setup_plan(platform, org, monkeypatch)
    assert platform.put("/admin/plans/starter", json=plan(account_security=True)).status_code == 200
    sid = alice.cookies.get(identity.COOKIE)
    who = users.session_user(sid, touch=False)
    request = Request({"type": "http", "headers": [(b"cookie", f"{identity.COOKIE}={sid}".encode())]})

    def unexpected_connection(_org):
        raise AssertionError("Settings status must use its existing connection")

    monkeypatch.setattr(plans, "current", unexpected_connection)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with closing(users._db()) as writer, writer:
            assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert writer.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE orgs SET name = 'Pending rename' WHERE id = ?", (org,))
            result = pool.submit(account_security.status, request, who).result(timeout=2)
            assert result["enabled"] and result["sessions"][0]["current"]
