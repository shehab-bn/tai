"""SQLite storage for API conversations and approval requests."""
from __future__ import annotations

import fcntl
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import asdict

from tosai.core import org_control, plans
from tosai.core.settings import data_dir
from tosai.core.tenancy import STAFF_ORG, connect

from .agent import ApprovalRequest, Session


@contextmanager
def _db():
    with closing(connect()) as con, con:
        yield con


class ChatSession(Session):
    def save(self) -> None:
        with _db() as con:
            con.execute("UPDATE api_chats SET messages = ? WHERE id = ? AND org_id = ?",
                        (json.dumps(self.messages), self.id, self.org_id))


@contextmanager
def active_api():
    """Keep startup recovery from interrupting another API process."""
    with (data_dir() / "tosai-api.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("TosAI API is already running for this data directory") from exc
        initialize()
        yield


def initialize() -> None:
    with _db() as con:
        con.execute("UPDATE api_approvals SET interrupted = 1 WHERE interrupted = 0")
        con.execute(
            "INSERT INTO api_events (chat_id, event, org_id) SELECT id, ?, org_id FROM api_chats WHERE busy = 1",
            (json.dumps({"type": "error", "text": "Turn interrupted by API restart."}),),
        )
        con.execute("UPDATE api_chats SET busy = 0 WHERE busy = 1")


def project_tables(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS api_projects (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        owner TEXT NOT NULL, name TEXT NOT NULL, root TEXT
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_project_chats (
        chat_id TEXT PRIMARY KEY REFERENCES api_chats(id) ON DELETE CASCADE,
        project_id TEXT NOT NULL REFERENCES api_projects(id)
    )""")


def create(chat: Session, project_id: str | None = None) -> None:
    with _db() as con:
        if project_id is not None:
            project_tables(con)
            if not con.execute(
                "SELECT 1 FROM api_projects WHERE id=? AND org_id=? AND owner=?",
                (project_id, chat.org_id, chat.user),
            ).fetchone():
                raise KeyError(project_id)
        con.execute("INSERT INTO api_chats (id, user, role, profile, messages, org_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (chat.id, chat.user, chat.role, chat.profile, json.dumps(chat.messages), chat.org_id))
        if project_id is not None:
            con.execute("INSERT INTO api_project_chats VALUES (?, ?)", (chat.id, project_id))


def get(sid: str, user: str, org_id: int = STAFF_ORG) -> ChatSession | None:
    with _db() as con:
        row = con.execute("SELECT role, profile, messages FROM api_chats WHERE id = ? AND user = ? AND org_id = ?",
                          (sid, user, org_id)).fetchone()
    return ChatSession(sid, user, row[0], row[1], json.loads(row[2]), org_id) if row else None


def chats(user: str, org_id: int = STAFF_ORG) -> list[dict]:
    with _db() as con:
        project_tables(con)
        library = con.execute("SELECT 1 FROM sqlite_master WHERE name='chat_library'").fetchone()
        if library and getattr(plans.assigned(con, org_id), "chat_library", False):
            rows = con.execute("""SELECT c.id,c.profile,c.busy,COALESCE(c.title,'New chat'),p.id
                FROM api_chats c LEFT JOIN api_project_chats pc ON pc.chat_id=c.id
                LEFT JOIN api_projects p ON p.id=pc.project_id AND p.org_id=c.org_id AND p.owner=c.user
                LEFT JOIN chat_library lib ON lib.chat_id=c.id AND lib.org_id=c.org_id
                WHERE c.user=? AND c.org_id=? AND COALESCE(lib.archived,0)=0
                ORDER BY COALESCE(lib.pinned,0), c.rowid""", (user, org_id)).fetchall()
        else:
            rows = con.execute(
            "SELECT c.id, c.profile, c.busy, COALESCE(c.title, 'New chat'), p.id "
            "FROM api_chats c LEFT JOIN api_project_chats pc ON pc.chat_id = c.id "
            "LEFT JOIN api_projects p ON p.id = pc.project_id AND p.org_id = c.org_id AND p.owner = c.user "
            "WHERE c.user = ? AND c.org_id = ? ORDER BY c.rowid", (user, org_id),
        ).fetchall()
    return [{"id": sid, "profile": profile, "busy": bool(busy), "title": title,
             **({"project_id": project_id} if project_id else {})}
            for sid, profile, busy, title, project_id in rows]


def start(sid: str, text: str, org_id: int = STAFF_ORG, *, profile: str | None = None,
          attachment_ids=(), input_estimate: int = 0, display_choice=None, display_code=False) -> bool:
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        if org_control.suspended(con, org_id):
            raise plans.QuotaExceeded("Organization access is suspended.")
        row = con.execute(
            "SELECT profile FROM api_chats WHERE id = ? AND org_id = ? AND busy = 0",
            (sid, org_id),
        ).fetchone()
        if row is None:
            return False
        selected = row[0] if profile is None else profile
        effective = selected
        if display_choice is not None:
            from . import display_models

            current = display_models.pick(con, org_id, selected, text=text, code=display_code)
            if current != display_choice:
                raise plans.QuotaExceeded("The model tier changed. Select a tier and retry.")
            display_models.admit(con, org_id, current)
            effective = current.tier.route
        plans.admit(con, org_id, sid, effective, text, input_estimate=input_estimate)
        con.execute(
            "UPDATE api_chats SET busy = 1, profile = ?, title = COALESCE(title, ?) WHERE id = ? AND org_id = ? AND busy = 0",
            (selected, text[:60], sid, org_id),
        )
        if selected != row[0]:
            _append(con, sid, {"type": "model_switched", "profile": selected}, org_id)
        _append(con, sid, {"type": "user", "text": text,
                           **({"attachment_ids": attachment_ids} if attachment_ids else {})}, org_id)
        return True


def _append(con: sqlite3.Connection, sid: str, event: dict, org_id: int = STAFF_ORG) -> None:
    inserted = con.execute(
        "INSERT INTO api_events (chat_id, event, org_id) SELECT id, ?, org_id FROM api_chats "
        "WHERE id = ? AND org_id = ?", (json.dumps(event), sid, org_id),
    )
    if not inserted.rowcount:
        raise KeyError(sid)


def append(sid: str, event: dict, org_id: int = STAFF_ORG) -> None:
    with _db() as con:
        _append(con, sid, event, org_id)


def finish(sid: str, event: dict, org_id: int = STAFF_ORG) -> None:
    with _db() as con:
        _append(con, sid, event, org_id)
        con.execute("UPDATE api_chats SET busy = 0 WHERE id = ? AND org_id = ?", (sid, org_id))


def finish_if_busy(sid, event, org_id=STAFF_ORG):
    with _db() as con:
        changed = con.execute("UPDATE api_chats SET busy=0 WHERE id=? AND org_id=? AND busy=1",
                              (sid, org_id)).rowcount
        if changed:
            _append(con, sid, event, org_id)


def events(sid: str, after: int, org_id: int = STAFF_ORG) -> dict:
    with _db() as con:
        con.execute("BEGIN")
        snapshot = con.execute(
            "SELECT busy, (SELECT COUNT(*) FROM api_events WHERE chat_id = ? AND org_id = ?) "
            "FROM api_chats WHERE id = ? AND org_id = ?", (sid, org_id, sid, org_id),
        ).fetchone()
        if snapshot is None:
            raise KeyError(sid)
        busy, count = snapshot
        rows = con.execute("SELECT event FROM api_events WHERE chat_id = ? AND org_id = ? ORDER BY id LIMIT -1 OFFSET ?",
                           (sid, org_id, min(count, after) if after >= 0 else max(0, count + after))).fetchall()
    return {"events": [json.loads(row[0]) for row in rows], "next": count, "busy": bool(busy)}


def add_approval(req: ApprovalRequest, timeout: float, org_id: int = STAFF_ORG) -> None:
    with _db() as con:
        inserted = con.execute(
            "INSERT INTO api_approvals (id, chat_id, request, expires, org_id) "
            "SELECT ?, id, ?, ?, org_id FROM api_chats WHERE id = ? AND org_id = ?",
            (req.id, json.dumps(asdict(req)), time.time() + timeout, req.session, org_id),
        )
        if not inserted.rowcount:
            raise KeyError(req.session)


def approvals(aid: str | None = None, *, org_id: int = STAFF_ORG) -> list[ApprovalRequest]:
    with _db() as con:
        rows = con.execute(
            "SELECT request FROM api_approvals WHERE org_id = ? AND interrupted = 0 AND expires > ? "
            "AND id = COALESCE(?, id) ORDER BY rowid", (org_id, time.time(), aid),
        ).fetchall()
    return [ApprovalRequest(**json.loads(row[0])) for row in rows]


def remove_approval(aid: str, org_id: int = STAFF_ORG) -> None:
    with _db() as con:
        con.execute("DELETE FROM api_approvals WHERE id = ? AND org_id = ? AND interrupted = 0", (aid, org_id))


def interrupt_approval(aid: str, org_id: int = STAFF_ORG) -> None:
    with _db() as con:
        con.execute("UPDATE api_approvals SET interrupted = 1 WHERE id = ? AND org_id = ?", (aid, org_id))
