"""Authenticated schedule management and admission."""
import time
from contextlib import closing
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect

from .attachment_content import _reject_secret
from .identity import auth
from .model_admin import platform_admin

routes = APIRouter()
FIELDS = "id, prompt, profile, hours, email_notice, paused, next_at, outcome, latest_chat"
LABELS = FIELDS.split(", ")


class Schedule(BaseModel, extra="forbid"):
    prompt: str = Field(min_length=1, max_length=4000)
    profile: str = Field(pattern=r"^route:[a-z0-9][a-z0-9_-]{0,63}$")
    hours: int = Field(ge=1, le=168)
    email_notice: bool = False


class Pause(BaseModel, extra="forbid"):
    paused: bool


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS schedules (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        prompt TEXT NOT NULL, profile TEXT NOT NULL, hours INTEGER NOT NULL, email_notice INTEGER NOT NULL,
        paused INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL, outcome TEXT, latest_chat TEXT
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS schedules_due ON schedules(paused,next_at)")


def enabled(plan):
    return bool(plan and plan.scheduled_tasks)


def owner(who):
    if not who.id:
        raise HTTPException(403, "An account is required.")
    return who.org_id, who.id


@routes.get("/settings/schedules")
def get(who=Depends(auth)):
    org, uid = owner(who)
    with closing(connect()) as con, con:
        setup(con)
        plan = plans.assigned(con, org)
        rows = con.execute(f"SELECT {FIELDS} FROM schedules WHERE org_id=? AND user_id=? ORDER BY next_at", (org, uid))
        return {"allowed": enabled(plan), "routes": plan.routes if enabled(plan) else [],
                "schedules": [dict(zip(LABELS, row)) for row in rows]}


@routes.post("/settings/schedules", status_code=201)
def create(body: Schedule, who=Depends(auth)):
    org, uid = owner(who)
    prompt = body.prompt.strip()
    if not prompt:
        raise HTTPException(422, "A scheduled prompt is required.")
    try:
        _reject_secret(prompt)
    except HTTPException:
        raise HTTPException(422, "Scheduled prompt appears to contain credentials.") from None
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        plan = plans.assigned(con, org)
        if not enabled(plan) or body.profile not in plan.routes:
            raise HTTPException(403, "Scheduled tasks or this model route are unavailable on your plan.")
        if len(prompt) > plan.max_chat_chars:
            raise HTTPException(422, "This prompt exceeds your plan's chat length limit.")
        if con.execute("SELECT count(*) FROM schedules WHERE org_id=?", (org,)).fetchone()[0] >= plan.max_schedules:
            raise HTTPException(429, "Scheduled task limit reached.")
        sid = uuid4().hex
        con.execute("""INSERT INTO schedules(id,org_id,user_id,prompt,profile,hours,email_notice,next_at)
            VALUES (?,?,?,?,?,?,?,?)""", (sid, org, uid, prompt, body.profile, body.hours,
                                         body.email_notice, time.time() + body.hours * 3600))
        audit.record_in(con, "schedule_created", who.email, org_id=org, schedule=sid, interval_hours=body.hours)
    return {"id": sid}


@routes.patch("/settings/schedules/{sid}")
def pause(sid: str, body: Pause, who=Depends(auth)):
    org, uid = owner(who)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not body.paused and not enabled(plans.assigned(con, org)):
            raise HTTPException(403, "Scheduled tasks are unavailable on your plan.")
        row = con.execute("""UPDATE schedules SET paused=?, next_at=?+3600*hours
                             WHERE id=? AND org_id=? AND user_id=?""",
                          (body.paused, time.time(), sid, org, uid))
        if not row.rowcount:
            raise HTTPException(404, "Schedule unavailable.")
        audit.record_in(con, "schedule_paused" if body.paused else "schedule_resumed",
                        who.email, org_id=org, schedule=sid)
    return {"paused": body.paused}


@routes.delete("/settings/schedules/{sid}")
def delete(sid: str, who=Depends(auth)):
    org, uid = owner(who)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not con.execute("DELETE FROM schedules WHERE id=? AND org_id=? AND user_id=?", (sid, org, uid)).rowcount:
            raise HTTPException(404, "Schedule unavailable.")
        audit.record_in(con, "schedule_deleted", who.email, org_id=org, schedule=sid)
    return {"deleted": True}


@routes.get("/admin/schedule-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        return [{"org_id": org, "active": active, "total": total} for org, active, total in con.execute(
            "SELECT org_id,sum(paused=0),count(*) FROM schedules GROUP BY org_id")]
