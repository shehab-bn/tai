import hashlib
import json
import sqlite3
import time
from contextlib import closing

import pytest

from tosai.core import audit, tenancy, users
from tosai.orchestrator import state


def test_legacy_rows_and_audit_chain_move_to_staff(isolated):
    folder = isolated / "data"
    folder.mkdir()
    password = "synthetic migration password"
    sid = "synthetic-session-id"
    with closing(sqlite3.connect(folder / "tosai.db")) as con, con:
        con.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL COLLATE NOCASE,
            name TEXT NOT NULL, role TEXT NOT NULL, pw TEXT NOT NULL, fails INTEGER NOT NULL,
            locked_until REAL NOT NULL, disabled INTEGER NOT NULL, created REAL NOT NULL);
        CREATE TABLE sessions (sid_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id),
            created REAL NOT NULL, expires REAL NOT NULL);
        CREATE TABLE api_chats (id TEXT PRIMARY KEY, user TEXT NOT NULL, role TEXT NOT NULL,
            profile TEXT NOT NULL, messages TEXT NOT NULL, title TEXT, busy INTEGER NOT NULL);
        CREATE TABLE api_events (id INTEGER PRIMARY KEY, chat_id TEXT REFERENCES api_chats(id), event TEXT);
        CREATE TABLE api_approvals (id TEXT PRIMARY KEY, chat_id TEXT REFERENCES api_chats(id),
            request TEXT NOT NULL, expires REAL NOT NULL, interrupted INTEGER NOT NULL);
        INSERT INTO api_chats VALUES ('chat', 'legacy@example.com', 'admin', 'default', '[]', 'Legacy', 1);
        INSERT INTO api_events VALUES (10, 'chat', '{"type":"user","text":"old history"}');
        INSERT INTO api_approvals VALUES ('old-approval', 'chat', '{}', 9999999999, 0);
        """)
        now = time.time()
        con.execute("INSERT INTO users VALUES (17, ?, 'Legacy', 'admin', ?, 0, 0, 0, ?)",
                    ("legacy@example.com", users.hash_password(password), now))
        con.execute("INSERT INTO sessions VALUES (?, 17, ?, ?)",
                    (hashlib.sha256(sid.encode()).hexdigest(), now, now + 1000))

    legacy = {"ts": now, "event": "read", "actor": "legacy", "prev": audit.GENESIS}
    legacy["hash"] = hashlib.sha256(json.dumps(legacy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    original = (json.dumps(legacy) + "\n").encode()
    audit.log_path().write_bytes(original)
    state.initialize()
    staff = users.session_user(sid)
    assert (staff.id, staff.org_id, staff.role, staff.platform_admin) == (17, tenancy.STAFF_ORG, "admin", False)
    assert users.login(staff.email, password)[1] == staff
    assert tenancy.list_orgs() == [{"id": tenancy.STAFF_ORG, "name": "Toshost staff"}]
    assert state.get("chat", staff.email).messages == []
    assert [event["type"] for event in state.events("chat", 0)["events"]] == ["user", "error"]
    assert state.approvals() == []
    with closing(tenancy.connect()) as con:
        assert con.execute("SELECT org_id, interrupted FROM api_approvals").fetchall() == [(staff.org_id, 1)]
        assert con.execute("SELECT DISTINCT org_id FROM api_events").fetchall() == [(staff.org_id,)]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []

    client_id = tenancy.create_org("Customer")
    assert state.get("chat", staff.email, client_id) is None
    assert audit.tail(org_id=client_id) == []
    assert audit.log_path().read_bytes() == original
    assert audit.record("read", "legacy")["prev"] == legacy["hash"]
    assert audit.verify() == (True, 2, "chain intact")
    state.initialize()
    assert state.events("chat", 0)["next"] == 2


def test_failed_migration_rolls_back(tmp_path):
    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE api_events (id INTEGER PRIMARY KEY, chat_id TEXT REFERENCES api_chats(id), event TEXT)")
        con.execute("INSERT INTO api_events VALUES (1, 'missing-chat', '{}')")
    with pytest.raises(RuntimeError, match="invalid references"):
        tenancy.connect(path)
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA user_version").fetchone() == (0,)
        assert con.execute("SELECT * FROM api_events").fetchone() == (1, "missing-chat", "{}")
        assert con.execute("SELECT name FROM sqlite_master WHERE name = 'orgs'").fetchone() is None


def test_v1_upgrade_rejects_duplicates_then_enforces_global_email(tmp_path):
    path = tmp_path / "v1.sqlite"
    with closing(sqlite3.connect(path)) as con:
        tenancy._upgrade(con)
        with con:
            org = con.execute("INSERT INTO orgs(name) VALUES ('Client')").lastrowid
            insert = "INSERT INTO users(email,name,role,pw,created,org_id) VALUES (?, 'Admin', 'admin', 'fixture', 0, ?)"
            con.execute(insert, ("shared@example.com", tenancy.STAFF_ORG))
            con.execute(insert, ("Shared@example.com", org))

    with pytest.raises(RuntimeError, match="Resolve duplicate"):
        tenancy.connect(path)
    with closing(sqlite3.connect(path)) as con, con:
        assert con.execute("PRAGMA user_version").fetchone() == (1,)
        assert con.execute("SELECT COUNT(*) FROM users").fetchone() == (2,)
        con.execute("UPDATE users SET email='client@example.com' WHERE org_id=?", (org,))

    with closing(tenancy.connect(path)) as con, con:
        assert con.execute("PRAGMA user_version").fetchone() == (3,)
        assert con.execute("SELECT COUNT(*) FROM users").fetchone() == (2,)
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(insert, ("SHARED@example.com", org))
