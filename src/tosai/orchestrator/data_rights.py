"""Owner export and organization retention for the chat store."""
import asyncio
from contextlib import closing
import json
import logging
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from .identity import auth

routes = APIRouter(prefix="/settings/data")


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS org_retention (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id), days INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS chat_activity (
        chat_id TEXT PRIMARY KEY REFERENCES api_chats(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), last_active REAL NOT NULL)""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS record_chat_creation AFTER INSERT ON api_chats
        BEGIN INSERT OR IGNORE INTO chat_activity VALUES (NEW.id, NEW.org_id, unixepoch()); END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS record_chat_activity AFTER INSERT ON api_events
        BEGIN INSERT INTO chat_activity VALUES (NEW.chat_id, NEW.org_id, unixepoch())
            ON CONFLICT(chat_id) DO UPDATE SET last_active=unixepoch()
            WHERE chat_activity.org_id=NEW.org_id; END""")


def enabled(con, org):
    return getattr(plans.assigned(con, org), "data_retention", False)


class Retention(BaseModel):
    days: Literal[30, 90, 365] | None


@routes.get("/retention")
def get_retention(who=Depends(auth)):
    if not who.id or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    with closing(connect()) as con:
        setup(con)
        row = con.execute("SELECT days FROM org_retention WHERE org_id=?", (who.org_id,)).fetchone()
        return {"enabled": bool(enabled(con, who.org_id)), "days": row[0] if row else None}


@routes.put("/retention")
def configure_retention(body: Retention, who=Depends(auth)):
    if not who.id or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if body.days is not None and not enabled(con, who.org_id):
            raise HTTPException(403, "Chat retention is disabled on your plan.")
        con.execute("INSERT OR REPLACE INTO org_retention VALUES (?, ?)", (who.org_id, body.days))
        audit.record_in(con, "chat_retention_set", who.email, org_id=who.org_id, days=body.days)
    return {"days": body.days}


def purge(now=None):
    from .attachment_api import delete_chat_rows

    timestamp = time.time() if now is None else now
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        policies = con.execute("SELECT org_id,days FROM org_retention WHERE days IS NOT NULL").fetchall()
        for org, days in policies:
            if days not in (30, 90, 365) or not enabled(con, org):
                continue
            con.execute("""INSERT OR IGNORE INTO chat_activity
                           SELECT id,org_id,? FROM api_chats WHERE org_id=?""", (timestamp, org))
            expired = con.execute("""
                SELECT c.id,c.user FROM api_chats c JOIN chat_activity a ON a.chat_id=c.id AND a.org_id=c.org_id
                WHERE c.org_id=? AND c.busy=0 AND a.last_active<? ORDER BY a.last_active LIMIT 25
            """, (org, timestamp - 86400 * days)).fetchall()
            for sid, owner in expired:
                delete_chat_rows(con, org, sid, owner)
                audit.record_in(con, "chat_retention_deleted", "retention", org_id=org, session=sid)


async def loop():
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(purge)
        except Exception:
            logging.getLogger(__name__).error("Chat retention run could not finish.")


@routes.get("/export")
def download(who=Depends(auth)):
    if not who.id:
        raise HTTPException(403, "Signed-in account required.")
    output = []
    remaining = 2 * 1024 * 1024
    with closing(connect()) as con, con:
        con.execute("BEGIN")
        rows = con.execute("""SELECT c.id,c.title,e.event FROM api_chats c LEFT JOIN api_events e
            ON e.chat_id=c.id AND e.org_id=c.org_id
            AND json_extract(e.event,'$.type') IN ('user','assistant')
            WHERE c.org_id=? AND c.user=? ORDER BY c.rowid,e.id LIMIT 5001""", (who.org_id, who.email))
        for sid, title, record in rows:
            event = json.loads(record) if record else {}
            item = {"chat_id": sid, "title": title, "role": event.get("type"), "text": event.get("text"),
                    "attachment_ids": event.get("attachment_ids", [])}
            serialized = json.dumps(item, ensure_ascii=False).encode()
            remaining -= len(serialized) + 1
            if remaining < 0 or len(output) == 5000:
                raise HTTPException(413, "Combined export is too large. Export individual chats.")
            output.append(serialized)
    audit.record("account_chat_exported", who.email, org_id=who.org_id, records=len(output))
    return Response(b"[" + b",".join(output) + b"]", media_type="application/json", headers={
        "Content-Disposition": 'attachment; filename="tosai-chat-data.json"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
