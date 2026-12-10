"""Owner-scoped chat management and transcript export."""
from contextlib import closing
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from . import state
from .identity import auth

routes = APIRouter()


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS chat_library (
        chat_id TEXT PRIMARY KEY REFERENCES api_chats(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), pinned INTEGER NOT NULL DEFAULT 0,
        archived INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS chat_feedback (
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        event_id INTEGER NOT NULL REFERENCES api_events(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), vote TEXT NOT NULL,
        PRIMARY KEY (chat_id, event_id))""")


def _enabled(con, who):
    if not who.id or not getattr(plans.assigned(con, who.org_id), "chat_library", False):
        raise HTTPException(403, "Chat library is disabled on your plan.")
    setup(con)


def _own(con, who, sid):
    row = con.execute("SELECT title,busy FROM api_chats WHERE id=? AND org_id=? AND user=?",
                      (sid, who.org_id, who.email)).fetchone()
    if row is None:
        raise HTTPException(404, "No such chat.")
    return row


class ChatUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    pinned: bool | None = None
    archived: bool | None = None
    project_id: str | None = Field(default=None, max_length=64)


@routes.get("/chat-library")
def library(q: str = Query(default="", max_length=120), archived: bool = False, who=Depends(auth)):
    term = q.strip().lower()
    with closing(connect()) as con, con:
        _enabled(con, who)
        state.project_tables(con)
        rows = con.execute("""
            SELECT ch.id, COALESCE(ch.title,'New chat'), ch.profile, ch.busy, project.id,
                   COALESCE(lib.pinned,0), COALESCE(lib.archived,0)
            FROM api_chats ch LEFT JOIN chat_library lib ON lib.chat_id=ch.id AND lib.org_id=ch.org_id
            LEFT JOIN api_project_chats rel ON rel.chat_id=ch.id
            LEFT JOIN api_projects project ON project.id=rel.project_id AND project.org_id=ch.org_id AND project.owner=ch.user
            WHERE ch.org_id=? AND ch.user=? AND COALESCE(lib.archived,0)=?
            AND (?='' OR instr(lower(COALESCE(ch.title,'')),?)>0 OR EXISTS (
                SELECT 1 FROM api_events e WHERE e.org_id=ch.org_id AND e.chat_id=ch.id
                AND json_extract(e.event,'$.type') IN ('user','assistant')
                AND instr(lower(json_extract(e.event,'$.text')),?)>0
            ))
            ORDER BY COALESCE(lib.pinned,0) DESC, ch.rowid DESC LIMIT 100
        """, (who.org_id, who.email, archived, term, term, term))
        return [{"id": sid, "title": title, "profile": profile, "busy": bool(busy),
                 "project_id": project_id, "pinned": bool(pinned), "archived": bool(hidden)}
                for sid, title, profile, busy, project_id, pinned, hidden in rows]


@routes.patch("/sessions/{sid}/library")
def update(sid: str, form: ChatUpdate, who=Depends(auth)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        _enabled(con, who)
        _, busy = _own(con, who, sid)
        if busy and "project_id" in form.model_fields_set:
            raise HTTPException(409, "Wait for the reply before moving this chat.")
        if form.title is not None:
            title = form.title.strip()
            if not title:
                raise HTTPException(422, "Enter a chat title.")
            con.execute("UPDATE api_chats SET title=? WHERE id=? AND org_id=? AND user=?",
                        (title, sid, who.org_id, who.email))
        con.execute("""INSERT INTO chat_library VALUES (?, ?, COALESCE(?,0), COALESCE(?,0))
                       ON CONFLICT(chat_id) DO UPDATE SET pinned=COALESCE(?,pinned), archived=COALESCE(?,archived)
                       WHERE chat_library.org_id=excluded.org_id""",
                    (sid, who.org_id, form.pinned, form.archived, form.pinned, form.archived))
        if "project_id" in form.model_fields_set:
            state.project_tables(con)
            if form.project_id and not con.execute("SELECT 1 FROM api_projects WHERE id=? AND org_id=? AND owner=?",
                                                  (form.project_id, who.org_id, who.email)).fetchone():
                raise HTTPException(404, "No such project.")
            con.execute("DELETE FROM api_project_chats WHERE chat_id=?", (sid,))
            if form.project_id:
                con.execute("INSERT INTO api_project_chats VALUES (?, ?)", (sid, form.project_id))
        audit.record_in(con, "chat_library_updated", who.email, org_id=who.org_id,
                        session=sid, fields=sorted(form.model_fields_set))
    return {"updated": True}


@routes.get("/sessions/{sid}/export")
def export(sid: str, format: Literal["json", "md"] = "json", who=Depends(auth)):
    transcript = []
    count = 0
    with closing(connect()) as con, con:
        con.execute("BEGIN")
        _enabled(con, who)
        title, _ = _own(con, who, sid)
        for role, text in con.execute("""
            SELECT json_extract(event,'$.type'),json_extract(event,'$.text')
            FROM api_events WHERE chat_id=? AND org_id=?
            AND json_extract(event,'$.type') IN ('user','assistant') ORDER BY id LIMIT 2001
        """, (sid, who.org_id)):
            if isinstance(text, str):
                count += len(text.encode())
                if count > 1024 * 1024 or len(transcript) >= 2000:
                    raise HTTPException(413, "Chat export exceeds its size limit.")
                transcript.append({"role": role, "text": text})
    if format == "json":
        output = json.dumps({"title": title, "messages": transcript}, ensure_ascii=False)
    else:
        output = "\n\n".join(f"## {message['role'].capitalize()}\n\n{message['text']}" for message in transcript)
    audit.record("chat_exported", who.email, org_id=who.org_id, session=sid, format=format, messages=len(transcript))
    return Response(output, media_type="application/json" if format == "json" else "text/plain", headers={
        "Content-Disposition": f'attachment; filename="tosai-chat.{format}"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


class Feedback(BaseModel):
    event: int = Field(ge=0)
    vote: Literal["up", "down"]


@routes.put("/sessions/{sid}/feedback")
def feedback(sid: str, form: Feedback, who=Depends(auth)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        _enabled(con, who)
        _own(con, who, sid)
        event = con.execute("SELECT id, json_extract(event,'$.type') FROM api_events WHERE chat_id=? AND org_id=? "
                            "ORDER BY id LIMIT 1 OFFSET ?", (sid, who.org_id, form.event)).fetchone()
        if not event or event[1] != "assistant":
            raise HTTPException(404, "No such reply.")
        con.execute("INSERT OR REPLACE INTO chat_feedback VALUES (?, ?, ?, ?)",
                    (sid, event[0], who.org_id, form.vote))
        audit.record_in(con, "chat_feedback_saved", who.email, org_id=who.org_id, session=sid, vote=form.vote)
    return {"saved": True}
