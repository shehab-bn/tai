"""Organization- and chat-scoped workspace storage."""
import asyncio
import time
from contextlib import closing, contextmanager

from fastapi import HTTPException

from tosai.core import plans
from tosai.core.tenancy import connect

from .workspace_archive import MAX_FILES, validate_tree

HOUR = 3600


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS code_workspaces (
        org_id INTEGER NOT NULL REFERENCES orgs(id),
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        expires REAL NOT NULL, PRIMARY KEY (org_id, chat_id)
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS workspace_expiry ON code_workspaces(expires)")
    con.execute("""CREATE TABLE IF NOT EXISTS code_files (
        org_id INTEGER NOT NULL, chat_id TEXT NOT NULL, path TEXT NOT NULL,
        original BLOB, content BLOB, PRIMARY KEY (org_id, chat_id, path),
        FOREIGN KEY (org_id, chat_id) REFERENCES code_workspaces(org_id, chat_id) ON DELETE CASCADE
    )""")

    con.execute("""CREATE TABLE IF NOT EXISTS code_backups (
        org_id INTEGER NOT NULL, chat_id TEXT NOT NULL, id TEXT NOT NULL,
        path TEXT NOT NULL, before BLOB, after BLOB NOT NULL, PRIMARY KEY (org_id, chat_id, id),
        FOREIGN KEY (org_id, chat_id) REFERENCES code_workspaces(org_id, chat_id) ON DELETE CASCADE
    )""")


def _prune(con, now):
    con.execute("DELETE FROM code_workspaces WHERE expires <= ?", (now,))


def prune():
    with closing(connect()) as con, con:
        _setup(con)
        _prune(con, time.time())


async def expire_idle():
    while True:
        await asyncio.to_thread(prune)
        await asyncio.sleep(HOUR)


def available(who, chat_id):
    with closing(connect()) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'code_workspaces'").fetchone():
            return False
        active = con.execute("""
            SELECT 1 FROM code_workspaces AS w JOIN api_chats AS c
            ON c.org_id = w.org_id AND c.id = w.chat_id
            WHERE w.org_id = ? AND w.chat_id = ? AND c.user = ? AND w.expires > ?
        """, (who.org_id, chat_id, who.email, time.time())).fetchone()
        if not active:
            return False
        plan = plans.assigned(con, who.org_id)
        return bool(plan and "coding" in plan.tools)


@contextmanager
def workspace(who, chat_id, *, create=False):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        scope = (who.org_id, chat_id)
        if not con.execute("SELECT 1 FROM api_chats WHERE org_id = ? AND id = ? AND user = ?",
                           (*scope, who.email)).fetchone():
            raise HTTPException(404, "No such chat.")
        plan = plans.assigned(con, who.org_id)
        if not plan or "coding" not in plan.tools:
            raise HTTPException(403, "Coding workspaces are unavailable on your organization's plan.")
        _setup(con)
        now = time.time()
        _prune(con, now)
        expires = now + plan.workspace_idle_days * 24 * HOUR
        existing = con.execute("SELECT 1 FROM code_workspaces WHERE org_id = ? AND chat_id = ?", scope).fetchone()
        if existing:
            con.execute("UPDATE code_workspaces SET expires = ? WHERE org_id = ? AND chat_id = ?",
                        (expires, *scope))
        elif create:
            count = con.execute("SELECT COUNT(*) FROM code_workspaces WHERE org_id = ?", scope[:1]).fetchone()[0]
            if count >= plan.max_workspaces:
                raise HTTPException(409, "Your organization has reached its workspace limit.")
            con.execute("INSERT INTO code_workspaces VALUES (?, ?, ?)", (*scope, expires))
        else:
            raise HTTPException(404, "No active workspace for this chat.")
        yield con, scope, plan.workspace_bytes


def files(con, scope):
    return {path: (original, content) for path, original, content in con.execute(
        "SELECT path, original, content FROM code_files WHERE org_id = ? AND chat_id = ? ORDER BY path", scope,
    )}


def edit(con, scope, quota, path, content):
    entries = files(con, scope)
    original, previous = entries.get(path, (None, None))
    if content is None and previous is None:
        raise HTTPException(404, "No such workspace file.")
    if original is None and content is None:
        del entries[path]
    else:
        entries[path] = original, content
    validate_tree([name for name, (_, current) in entries.items() if current is not None])
    size = sum(len(base or b"") + len(current or b"")
               for base, current in entries.values())
    (backup_bytes,) = con.execute(
        "SELECT coalesce(sum(coalesce(length(before), 0) + length(after)), 0) "
        "FROM code_backups WHERE org_id=? AND chat_id=?", scope,
    ).fetchone()
    if len(entries) > MAX_FILES or size + backup_bytes > quota:
        raise HTTPException(413, "Workspace storage limit exceeded.")
    if path in entries:
        con.execute("""INSERT INTO code_files VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(org_id, chat_id, path) DO UPDATE SET content = excluded.content""",
                    (*scope, path, original, content))
    else:
        con.execute("DELETE FROM code_files WHERE org_id = ? AND chat_id = ? AND path = ?", (*scope, path))


def replace(con, scope, entries):
    con.execute("DELETE FROM code_backups WHERE org_id=? AND chat_id=?", scope)
    con.execute("DELETE FROM code_files WHERE org_id = ? AND chat_id = ?", scope)
    con.executemany("INSERT INTO code_files VALUES (?, ?, ?, ?, ?)",
                    ((*scope, path, content, content) for path, content in entries.items()))
