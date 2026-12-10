from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from tosai.core import users

PW = "correct horse battery"


def test_hash_and_login():
    users.add_user("Ops@Example.com", "Ops", "operator", PW)
    sid, u = users.login("ops@example.com", PW)
    assert u.role == "operator" and users.session_user(sid).email == "ops@example.com"
    users.logout(sid)
    assert users.session_user(sid) is None


def test_rules():
    with pytest.raises(ValueError):
        users.add_user("a@b.co", "", "operator", "short")
    with pytest.raises(ValueError):
        users.add_user("not-an-email", "", "viewer", PW)
    with pytest.raises(ValueError):
        users.add_user("a@b.co", "", "root", PW)


def test_lockout_and_generic_errors():
    users.add_user("lock@example.com", "", "viewer", PW)
    for _ in range(users.MAX_FAILS):
        with pytest.raises(users.LoginError, match="Wrong email or password"):
            users.login("lock@example.com", "nope-nope-nope")
    with pytest.raises(users.LoginError, match="Too many"):
        users.login("lock@example.com", PW)  # right password, still locked
    with pytest.raises(users.LoginError, match="Wrong email or password"):
        users.login("nobody@example.com", PW)


def test_password_change_and_disable_kill_sessions():
    users.add_user("x@example.com", "", "viewer", PW)
    sid, _ = users.login("x@example.com", PW)
    users.set_password("x@example.com", PW + "!")
    assert users.session_user(sid) is None
    sid, _ = users.login("x@example.com", PW + "!")
    users.set_disabled("x@example.com", True)
    assert users.session_user(sid) is None
    with pytest.raises(users.LoginError):
        users.login("x@example.com", PW + "!")


def test_db_stores_no_plain_sessions_or_passwords(isolated):
    users.add_user("y@example.com", "", "viewer", PW)
    sid, _ = users.login("y@example.com", PW)
    raw = (isolated / "data" / "tosai.db").read_bytes()
    assert PW.encode() not in raw and sid.encode() not in raw


def test_api_cookie_flow(monkeypatch):
    monkeypatch.delenv("TOSAI_API_TOKENS", raising=False)
    users.add_user("web@example.com", "Web", "admin", PW)
    from tosai.orchestrator.api import app
    with TestClient(app) as c:
        assert c.post("/auth/login", json={"email": "web@example.com", "password": "bad-password!"}).status_code == 401
        r = c.post("/auth/login", json={"email": "web@example.com", "password": PW})
        assert r.status_code == 200 and r.json()["role"] == "admin"
        sc = r.headers["set-cookie"].lower()
        assert "httponly" in sc and "samesite=strict" in sc
        assert c.get("/me").json()["name"] == "Web"
        # cookie writes need the CSRF header
        assert c.post("/sessions", json={}).status_code == 403
        assert c.post("/sessions", json={}, headers={"X-TosAI": "1"}).status_code == 200
        assert c.post("/auth/logout").status_code == 403
        assert c.get("/me").status_code == 200
        assert c.post("/auth/logout", headers={"X-TosAI": "1"}).status_code == 200
        assert c.get("/me").status_code == 401


@pytest.mark.parametrize("role, expected", [(None, 401), ("viewer", 403), ("operator", 403), ("admin", 403)])
def test_admin_user_routes_require_role_and_write_header(role, expected):
    from tosai.orchestrator.api import app

    email = "caller@example.com"
    users.add_user(email, "Caller", role or "admin", PW)
    with TestClient(app) as client:
        if role:
            sid, _ = users.login(email, PW)
            client.cookies.set("tosai_sid", sid)
        assert client.get("/users").status_code == (200 if role == "admin" else expected)
        headers = {} if role == "admin" else {"X-TosAI": "1"}
        for path, extra in (
            ("/users", {"name": "New", "role": "admin", "password": PW}),
            ("/users/role", {"role": "admin"}),
            ("/users/disable", {}),
            ("/users/disable", {"disabled": False}),
            ("/users/password", {"password": "new correct horse"}),
        ):
            response = client.post(path, headers=headers, json={"email": email, **extra})
            assert response.status_code == expected
        if role:
            assert users.session_user(sid).role == role


def test_admin_manages_users_and_audits_changes():
    from tosai.core import audit
    from tosai.orchestrator.api import app

    admin = "admin@example.com"
    email = "target@example.com"
    new_password = "new correct horse"
    users.add_user(admin, "Admin", "admin", PW)
    sid, _ = users.login(admin, PW)
    with TestClient(app, headers={"X-TosAI": "1"}) as client:
        client.cookies.set("tosai_sid", sid)
        body = {"email": email, "name": "Target", "role": "viewer", "password": PW}
        assert client.post("/users", json={**body, "password": "short"}).status_code == 422
        invalid = client.post("/users", json={**body, "password": [PW]})
        assert invalid.status_code == 422 and PW not in invalid.text
        assert client.post("/users", json=body).status_code == 201
        assert client.post("/users", json=body).status_code == 409
        target_sid, _ = users.login(email, PW)

        assert client.post("/users/role", json={"email": email, "role": "owner"}).status_code == 422
        assert client.post("/users/role", json={"email": email.upper(), "role": "operator"}).status_code == 200
        assert users.session_user(target_sid).role == "operator"
        password = {"email": email, "password": new_password}
        assert client.post("/users/password", json=password).status_code == 200
        assert users.session_user(target_sid) is None
        with pytest.raises(users.LoginError):
            users.login(email, PW)
        target_sid, _ = users.login(email, new_password)

        assert client.post("/users/disable", json={"email": "missing@example.com"}).status_code == 404
        assert client.post("/users/disable", json={"email": email}).status_code == 200
        assert users.session_user(target_sid) is None
        with pytest.raises(users.LoginError):
            users.login(email, new_password)
        result = client.get("/users")
        assert PW not in result.text and new_password not in result.text
        account = next(row for row in result.json() if row["email"] == email)
        assert account["disabled"] and account["role"] == "operator" and "pw" not in account

        assert client.post("/users/disable", json={"email": email, "disabled": False}).status_code == 200
        assert users.session_user(target_sid) is None
        enabled_sid, _ = users.login(email, new_password)
        assert users.session_user(enabled_sid).role == "operator"

    records = audit.tail(20)
    assert [r["event"] for r in records] == ["user_add", "user_role", "user_passwd", "user_disable", "user_enable"]
    assert all(r["actor"] == admin and r["email"] == email for r in records)
    assert PW not in str(records) and new_password not in str(records)

def test_admin_cannot_remove_own_access():
    from tosai.core import audit
    from tosai.orchestrator.api import app

    email = "caller@example.com"
    users.add_user(email, "", "admin", PW)
    users.add_user("backup@example.com", "", "admin", PW)
    sid, _ = users.login(email, PW)
    with TestClient(app, headers={"X-TosAI": "1"}) as client:
        client.cookies.set("tosai_sid", sid)
        body = {"email": f" {email.upper()} "}
        assert client.post("/users/role", json={**body, "role": "viewer"}).status_code == 403
        assert client.post("/users/disable", json=body).status_code == 403
    assert users.session_user(sid).role == "admin"
    assert not audit.tail(20)


def test_concurrent_changes_preserve_last_enabled_admin():
    first = "first@example.com"
    second = "second@example.com"
    users.add_user(first, "", "admin", PW)
    users.add_user(second, "", "admin", PW)

    with ThreadPoolExecutor(max_workers=2) as pool:
        demote = pool.submit(users.set_role, first, "operator")
        disable = pool.submit(users.set_disabled, second, True)
        outcomes = [job.exception() for job in (demote, disable)]

    assert outcomes.count(None) == 1
    assert sum(isinstance(result, users.LastActiveAdmin) for result in outcomes) == 1
    enabled = [row for row in users.list_users() if row["role"] == "admin" and not row["disabled"]]
    assert len(enabled) == 1
    with pytest.raises(users.LastActiveAdmin):
        users.set_role(enabled[0]["email"], "operator")
    with pytest.raises(users.LastActiveAdmin):
        users.set_disabled(enabled[0]["email"], True)


def test_account_lockout_is_scoped_by_organization():
    from tosai.core.tenancy import create_org

    first, second = create_org("One"), create_org("Two")
    email, other = "first@example.com", "second@example.com"
    users.add_user(email, "First", "admin", PW, org_id=first)
    users.add_user(other, "Second", "admin", PW, org_id=second)
    for _ in range(users.MAX_FAILS):
        with pytest.raises(users.LoginError):
            users.login(email, "incorrect password")
    with pytest.raises(users.LoginError, match="Too many failed attempts"):
        users.login(email, PW)
    sid, account = users.login(other, PW)
    assert account.org_id == second
    assert users.session_user(sid).org_id == second


def test_cli_platform_admin_staff_only_and_audited():
    from typer.testing import CliRunner
    from tosai.core import audit, tenancy
    from tosai.orchestrator.cli import app

    users.add_user("staff@example.com", "Staff", "viewer", PW)
    org = tenancy.create_org("Customer")
    users.add_user("client@example.com", "Client", "admin", PW, org_id=org)
    token, _ = users.login("staff@example.com", PW)
    cli = CliRunner()
    assert cli.invoke(app, ["user", "platform-admin", "client@example.com"]).exit_code == 1
    assert cli.invoke(app, ["user", "platform-admin", "STAFF@example.com"]).exit_code == 0
    assert users.session_user(token) is None
    token, staff = users.login("staff@example.com", PW)
    assert staff.platform_admin and staff.role == "viewer"
    assert cli.invoke(app, ["user", "platform-admin", "staff@example.com", "--off"]).exit_code == 0
    assert users.session_user(token) is None
    assert not users.login("staff@example.com", PW)[1].platform_admin
    records = [r for r in audit.tail() if r["event"] == "user_platform_admin"]
    assert [(r["email"], r["before"], r["after"]) for r in records] == [
        ("staff@example.com", False, True), ("staff@example.com", True, False),
    ]
    assert audit.verify()[0]


def test_sessions_have_idle_and_absolute_expiry(monkeypatch):
    now = 1_000_000
    monkeypatch.setattr(users.time, "time", lambda: now)
    email = "expiry@example.com"
    users.add_user(email, "", "viewer", PW)
    idle, _ = users.login(email, PW)
    active, _ = users.login(email, PW)
    for _ in range(users.SESSION_TTL // 1800 - 1):
        now += 1800
        assert users.session_user(active)
        if now < 1_000_000 + users.SESSION_IDLE_TTL:
            assert users.session_user(idle, touch=False)
    assert not users.session_user(idle)
    now += 1800
    assert not users.session_user(active)


def test_login_survives_api_restart_and_org_change_revokes():
    from contextlib import closing
    from tosai.core import tenancy
    from tosai.orchestrator.api import app

    email = "restart@example.com"
    account = users.add_user(email, "", "viewer", PW)
    with TestClient(app) as first:
        assert first.post("/auth/login", json={"email": email, "password": PW}).is_success
        cookie = first.cookies.get("tosai_sid")
    with TestClient(app, cookies={"tosai_sid": cookie}) as second:
        assert second.get("/me").json()["user"] == email
        with closing(tenancy.connect()) as con, con:
            con.execute("UPDATE users SET org_id=? WHERE id=?", (tenancy.create_org("Moved"), account.id))
            assert not con.execute("SELECT 1 FROM sessions WHERE user_id=?", (account.id,)).fetchone()
        assert second.get("/me").status_code == 401


def test_approval_poll_does_not_extend_idle_expiry(monkeypatch):
    from tosai.orchestrator.api import app

    now = 1_000_000
    monkeypatch.setattr(users.time, "time", lambda: now)
    email = "polling@example.com"
    users.add_user(email, "", "viewer", PW)
    sid, _ = users.login(email, PW)
    with TestClient(app, cookies={"tosai_sid": sid}) as client:
        now += users.SESSION_IDLE_TTL - 1
        assert client.get("/approvals").is_success
        now += 1
        assert client.get("/approvals").status_code == 401



@pytest.mark.parametrize(("email", "password"), [
    ("a" * 255, "synthetic-password"),
    ("test@example.com", "synthetic-password" * 100),
])
def test_login_rejects_oversize_fields_without_echoing_credentials(email, password):
    from tosai.orchestrator import api

    users.add_user("test@example.com", "Test", "viewer", PW)
    with TestClient(api.app) as client:
        result = client.post("/auth/login", json={"email": email, "password": password})
    assert result.status_code == 422
    assert email not in result.text and password not in result.text


def test_cli_user_add_audited_without_passwd_entry(monkeypatch):
    from typer.testing import CliRunner

    from tosai.core import audit
    from tosai.orchestrator import cli

    def missing_user():
        raise OSError("No passwd entry")

    monkeypatch.setattr(cli.getpass, "getuser", missing_user)
    monkeypatch.setattr(cli, "_ask_password", lambda: PW)
    result = CliRunner().invoke(cli.app, ["user", "add", "container@example.com"])
    assert result.exit_code == 0, result.exception
    _, user = users.login("container@example.com", PW)
    record, = [row for row in audit.tail() if row["event"] == "user_add"]
    assert record["email"] == user.email
    assert record["actor"] == f"uid:{cli.os.getuid()}"
    assert audit.verify()[0]
