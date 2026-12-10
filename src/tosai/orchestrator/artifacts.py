"""Versioned artifacts scoped to an authenticated chat owner."""
import time
from contextlib import closing
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect

from .artifact_preview import document
from .attachment_content import _reject_secret
from .identity import auth
from .model_admin import platform_admin

routes = APIRouter()
PROMPT = (
    "When a document or code artifact would help, you may put it at the end of your answer "
    "in a fenced block starting with three backticks followed by artifact:document, artifact:code, "
    "artifact:html, artifact:svg, or artifact:mermaid. The user can save the proposal."
)


class Draft(BaseModel, extra="forbid"):
    kind: Literal["document", "code", "html", "svg", "mermaid"]
    title: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=65536)


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS artifact_versions (
        org_id INTEGER NOT NULL, chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        id TEXT NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL,
        title TEXT NOT NULL, source TEXT NOT NULL, created REAL NOT NULL,
        PRIMARY KEY (org_id, chat_id, id, version)
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS artifact_usage ON artifact_versions(org_id)")


def owner(con, sid, who):
    plan = plans.assigned(con, who.org_id)
    if not who.id or not con.execute("SELECT 1 FROM api_chats WHERE id=? AND org_id=? AND user=?",
                                     (sid, who.org_id, who.email)).fetchone():
        raise HTTPException(404, "Chat unavailable.")
    if not plan or not plan.artifacts:
        raise HTTPException(403, "Artifacts are unavailable on this plan.")
    return plan


@routes.get("/sessions/{sid}/artifacts")
def list_artifacts(sid: str, who=Depends(auth)):
    with closing(connect()) as con, con:
        plan = owner(con, sid, who)
        setup(con)
        rows = con.execute("""SELECT id, version, title, kind FROM artifact_versions
            WHERE org_id=? AND chat_id=? ORDER BY created DESC LIMIT ?""",
                           (who.org_id, sid, plan.artifact_versions)).fetchall()
    return [{"id": aid, "version": version, "title": title, "kind": kind}
            for aid, version, title, kind in rows]


def write(sid, body, who, aid=None, *, on_saved=None):
    if len(body.source.encode()) > 65536:
        raise HTTPException(413, "An artifact can contain up to 64 KiB.")
    try:
        _reject_secret(body.title)
        _reject_secret(body.source)
    except HTTPException:
        raise HTTPException(422, "Artifact appears to contain credentials.") from None
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = owner(con, sid, who)
        setup(con)
        version = 1
        if aid:
            current = con.execute("SELECT max(version) FROM artifact_versions WHERE org_id=? AND chat_id=? AND id=?",
                                  (who.org_id, sid, aid)).fetchone()[0]
            if current is None:
                raise HTTPException(404, "Artifact unavailable.")
            version = current + 1
        else:
            aid = uuid4().hex
        used = con.execute("SELECT count(*) FROM artifact_versions WHERE org_id=?", (who.org_id,)).fetchone()[0]
        if used >= plan.artifact_versions:
            raise HTTPException(429, "Artifact version limit reached.")
        con.execute("INSERT INTO artifact_versions VALUES (?,?,?,?,?,?,?,?)",
                    (who.org_id, sid, aid, version, body.kind, body.title, body.source, time.time()))
        audit.record_in(con, "artifact_saved", who.email, org_id=who.org_id, session=sid,
                        artifact=aid, version=version, kind=body.kind, size=len(body.source.encode()))
        item = {"id": aid, "version": version, "title": body.title, "kind": body.kind}
        if on_saved is not None:
            on_saved(con, plan, item)
    return item


@routes.post("/sessions/{sid}/artifacts", status_code=201)
def create(sid: str, body: Draft, who=Depends(auth)):
    return write(sid, body, who)


@routes.post("/sessions/{sid}/artifacts/{aid}", status_code=201)
def edit(sid: str, aid: str, body: Draft, who=Depends(auth)):
    return write(sid, body, who, aid)


@routes.get("/sessions/{sid}/artifacts/{aid}/{version}")
def read(sid: str, aid: str, version: int, download: bool = False, who=Depends(auth)):
    with closing(connect()) as con, con:
        owner(con, sid, who)
        setup(con)
        row = con.execute("""SELECT title, kind, source FROM artifact_versions
            WHERE org_id=? AND chat_id=? AND id=? AND version=?""",
                          (who.org_id, sid, aid, version)).fetchone()
    if not row:
        raise HTTPException(404, "Artifact unavailable.")
    title, kind, source = row
    if download:
        return PlainTextResponse(source, headers={"Content-Disposition": 'attachment; filename="artifact.txt"',
                                                  "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
    return {"title": title, "kind": kind, "source": source, "preview": document(kind, source)}


@routes.get("/admin/artifact-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        return [{"org_id": org, "versions": count} for org, count in con.execute(
            "SELECT org_id, count(*) FROM artifact_versions GROUP BY org_id")]
