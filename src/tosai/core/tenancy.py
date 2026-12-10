"""Organization identities and the transactional upgrade from the staff-only DB."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .settings import data_dir

STAFF_ORG = 1

_USERS = """
CREATE TABLE users_v1 (
    id INTEGER PRIMARY KEY, email TEXT NOT NULL COLLATE NOCASE,
    name TEXT NOT NULL, role TEXT NOT NULL, pw TEXT NOT NULL,
    fails INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
    org_id INTEGER NOT NULL REFERENCES orgs(id),
    platform_admin INTEGER NOT NULL DEFAULT 0
        CHECK (platform_admin = 0 OR (platform_admin = 1 AND org_id = 1)),
    UNIQUE (org_id, email)
)
"""

# These definitions also cover databases created by only the API or only the CLI.
_LEGACY_TABLES = {
    "sessions": """sid_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                   created REAL NOT NULL, expires REAL NOT NULL""",
    "api_chats": """id TEXT PRIMARY KEY, user TEXT NOT NULL, role TEXT NOT NULL,
                    profile TEXT NOT NULL, messages TEXT NOT NULL, title TEXT,
                    busy INTEGER NOT NULL DEFAULT 0""",
    "api_events": """id INTEGER PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES api_chats(id),
                     event TEXT NOT NULL""",
    "api_approvals": """id TEXT PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES api_chats(id),
                        request TEXT NOT NULL, expires REAL NOT NULL, interrupted INTEGER NOT NULL DEFAULT 0""",
}


def _upgrade(con: sqlite3.Connection) -> None:
    with con:
        con.execute("BEGIN IMMEDIATE")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version >= 1:
            return
        if version != 0:
            raise RuntimeError(f"Unsupported TosAI database version {version}")
        con.execute("CREATE TABLE orgs (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
        con.execute("INSERT INTO orgs (id, name) VALUES (?, 'Toshost staff')", (STAFF_ORG,))
        con.execute(_USERS)
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
            con.execute(
                "INSERT INTO users_v1 SELECT id,email,name,role,pw,fails,locked_until,disabled,created,?,0 FROM users",
                (STAFF_ORG,),
            )
            con.execute("DROP TABLE users")
        con.execute("ALTER TABLE users_v1 RENAME TO users")
        for table, columns in _LEGACY_TABLES.items():
            con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
            con.execute(f"ALTER TABLE {table} ADD COLUMN org_id INTEGER NOT NULL DEFAULT {STAFF_ORG} REFERENCES orgs(id)")
        con.execute("CREATE INDEX org_chats ON api_chats(org_id, user)")
        con.execute("CREATE INDEX org_events ON api_events(org_id, chat_id, id)")
        con.execute("CREATE INDEX org_approvals ON api_approvals(org_id, expires)")
        if con.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("TosAI database contains invalid references")
        con.execute("PRAGMA user_version = 1")


def _upgrade_email(con: sqlite3.Connection) -> None:
    with con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("PRAGMA user_version").fetchone()[0] >= 2:
            return
        try:
            con.execute("CREATE UNIQUE INDEX users_global_email ON users(lower(trim(email)))")
        except sqlite3.IntegrityError:
            raise RuntimeError("Resolve duplicate TosAI account emails before upgrading") from None
        con.execute("PRAGMA user_version = 2")


def _upgrade_sessions(con: sqlite3.Connection) -> None:
    with con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("PRAGMA user_version").fetchone()[0] >= 3:
            return
        con.execute("ALTER TABLE sessions ADD COLUMN last_active REAL NOT NULL DEFAULT 0")
        con.execute("UPDATE sessions SET last_active=unixepoch()")
        con.execute("""CREATE TRIGGER revoke_sessions_on_org_change
            AFTER UPDATE OF org_id ON users WHEN OLD.org_id <> NEW.org_id
            BEGIN DELETE FROM sessions WHERE user_id=OLD.id; END""")
        con.execute("PRAGMA user_version = 3")


def connect(path: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(path if path is not None else data_dir() / "tosai.db", timeout=5.0)
    try:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            _upgrade(con)
        elif version not in (1, 2, 3):
            raise RuntimeError(f"Unsupported TosAI database version {version}")
        if version < 2:
            _upgrade_email(con)
        if version < 3:
            _upgrade_sessions(con)
        # WAL lets settings reads proceed while another request writes.
        if con.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            if con.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise RuntimeError("Could not enable WAL for TosAI database")
        con.execute("PRAGMA foreign_keys = ON")
        return con
    except BaseException:
        con.close()
        raise


def create_org(name: str) -> int:
    if not name.strip():
        raise ValueError("Organization name is required")
    with closing(connect()) as con, con:
        return con.execute("INSERT INTO orgs(name) VALUES (?)", (name.strip(),)).lastrowid


def list_orgs() -> list[dict]:
    with closing(connect()) as con:
        return [{"id": org_id, "name": name} for org_id, name in
                con.execute("SELECT id, name FROM orgs ORDER BY id")]
