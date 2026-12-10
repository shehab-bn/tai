"""Research jobs are dormant until a verified web transport is supplied."""
import asyncio
from contextlib import closing
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit
from tosai.core.tenancy import connect

from . import artifacts, event_stream, research, state, web_tools
from .attachment_content import _reject_secret
from .identity import auth
from .model_admin import platform_admin

routes = APIRouter()
_active = {}


class Query(BaseModel, extra="forbid"):
    topic: str = Field(min_length=1, max_length=256)


def verified_transport() -> web_tools.WebTools | None:
    """Production leaves this disconnected pending intended-host verification."""
    return None


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS research_daily (
        org_id INTEGER NOT NULL, day TEXT NOT NULL, runs INTEGER NOT NULL,
        searches INTEGER NOT NULL DEFAULT 0, pages INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(org_id,day)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS research_jobs (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        chat_id TEXT NOT NULL REFERENCES api_chats(id) ON DELETE CASCADE,
        actor TEXT NOT NULL, day TEXT NOT NULL, searches INTEGER NOT NULL DEFAULT 0,
        pages INTEGER NOT NULL DEFAULT 0
    )""")


def day():
    return datetime.now(UTC).date().isoformat()


def reserve(sid, who, run_id, start_day):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = artifacts.owner(con, sid, who)
        if not plan.deep_research or not plan.web_tools:
            raise HTTPException(403, "Research and web tools must be enabled on your plan.")
        setup(con)
        if not con.execute("""INSERT INTO research_daily(org_id,day,runs) VALUES (?,?,1)
            ON CONFLICT(org_id,day) DO UPDATE SET runs=runs+1 WHERE runs<?
            """, (who.org_id, start_day, plan.research_runs_per_day)).rowcount:
            raise HTTPException(429, "Daily research limit reached.")
        con.execute("INSERT INTO research_jobs(id,org_id,user_id,chat_id,actor,day) VALUES (?,?,?,?,?,?)",
                    (run_id, who.org_id, who.id, sid, who.email, start_day))
        state._append(con, sid, {"type": "research_started", "run": run_id}, who.org_id)
        audit.record_in(con, "research_started", who.email, org_id=who.org_id, session=sid, run=run_id)
    return research.Limits.from_plan(plan)


def _finish(con, scope, outcome):
    org, uid, sid, run_id = scope
    row = con.execute("""SELECT actor,day,searches,pages FROM research_jobs
                         WHERE id=? AND org_id=? AND user_id=? AND chat_id=?""", (run_id, org, uid, sid)).fetchone()
    if row is None:
        return False
    actor, start_day, searches, pages = row
    con.execute("DELETE FROM research_jobs WHERE id=? AND org_id=?", (run_id, org))
    con.execute("UPDATE research_daily SET searches=searches+?,pages=pages+? WHERE org_id=? AND day=?",
                (searches, pages, org, start_day))
    audit.record_in(con, "research_finished", actor, org_id=org, session=sid, run=run_id,
                    result=outcome, searches=searches, pages=pages)
    state._append(con, sid, {"type": "research_finished", "run": run_id, "status": outcome}, org)
    return True


def _close_job(scope, outcome):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        closed = _finish(con, scope, outcome)
    if closed:
        org, _, sid, _ = scope
        event_stream.notify(sid, org)


def recover():
    """Reconcile interrupted jobs after obtaining the API writer lock."""
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        for scope in con.execute("SELECT org_id,user_id,chat_id,id FROM research_jobs").fetchall():
            _finish(con, scope, "interrupted by restart")


async def execute(who, sid, run_id, topic, limits, transport):
    scope = who.org_id, who.id, sid, run_id
    outcome = "interrupted"

    async def progress(label, searches, pages):
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("""UPDATE research_jobs SET searches=?,pages=?
                    WHERE org_id=? AND user_id=? AND chat_id=? AND id=?""", (searches, pages, *scope)).rowcount:
                raise HTTPException(404, "Research job unavailable.")
            state._append(con, sid, {"type": "research_progress", "run": run_id, "label": label,
                                   "searches": searches, "pages": pages}, who.org_id)
        event_stream.notify(sid, who.org_id)

    try:
        report = await research.run(SimpleNamespace(org_id=who.org_id, user=who.email, id=sid),
                                    topic, limits, transport, progress)

        def save_report(con, plan, item):
            if not plan.deep_research or not plan.web_tools or not con.execute(
                "SELECT 1 FROM users WHERE id=? AND org_id=? AND disabled=0", (who.id, who.org_id)
            ).fetchone():
                raise HTTPException(403, "Research access changed.")
            state._append(con, sid, {"type": "research_report", "run": run_id,
                                   "artifact": item["id"], "version": item["version"], "urls": report.urls}, who.org_id)
            if not _finish(con, scope, "completed"):
                raise HTTPException(404, "Research job unavailable.")

        artifacts.write(sid, artifacts.Draft(kind="document", title="Research report", source=report.source),
                        who, on_saved=save_report)
        event_stream.notify(sid, who.org_id)
        outcome = "completed"
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except TimeoutError:
        outcome = "timed out"
    except Exception:
        outcome = "failed"
    finally:
        _active.pop(scope, None)
        _close_job(scope, outcome)


@routes.get("/research/status")
def status(who=Depends(auth), transport=Depends(verified_transport)):
    return {"available": isinstance(transport, web_tools.WebTools)}


@routes.post("/sessions/{sid}/research", status_code=202)
async def start(sid: str, body: Query, who=Depends(auth), transport=Depends(verified_transport)):
    if not isinstance(transport, web_tools.WebTools):
        raise HTTPException(503, "Research is unavailable while web egress verification is pending.")
    if not who.id or not state.get(sid, who.email, who.org_id):
        raise HTTPException(404, "Chat unavailable.")
    topic = body.topic.strip()
    if not topic:
        raise HTTPException(422, "Enter a research topic.")
    try:
        _reject_secret(topic)
    except HTTPException:
        raise HTTPException(422, "Research topic appears to contain credentials.") from None
    if len(_active) >= 4 or any(org == who.org_id for org, *_ in _active):
        raise HTTPException(429, "A research job is already running. Try again shortly.")
    run_id = uuid4().hex
    start_day = day()
    limits = reserve(sid, who, run_id, start_day)
    scope = who.org_id, who.id, sid, run_id
    event_stream.notify(sid, who.org_id)
    task = asyncio.create_task(execute(who, sid, run_id, topic, limits, transport))
    _active[scope] = task
    def completed(job):
        if _active.pop(scope, None) is not None and job.cancelled():
            _close_job(scope, "cancelled")
        if not job.cancelled():
            job.exception()

    task.add_done_callback(completed)
    return {"run": run_id}


@routes.post("/sessions/{sid}/research/{run_id}/cancel")
async def cancel(sid: str, run_id: str, who=Depends(auth)):
    task = _active.get((who.org_id, who.id, sid, run_id))
    if not task or not state.get(sid, who.email, who.org_id):
        raise HTTPException(404, "Research job unavailable.")
    task.cancel()
    return {"cancelled": True}


async def shutdown():
    jobs = tuple(_active.values())
    for job in jobs:
        job.cancel()
    await asyncio.gather(*jobs, return_exceptions=True)


@routes.get("/admin/research-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        return [{"org_id": org, "runs": runs, "searches": searches, "pages": pages}
                for org, runs, searches, pages in con.execute(
            "SELECT org_id,runs,searches,pages FROM research_daily WHERE day=?", (day(),))]


def cancel_organization(org):
    for (candidate, *_), task in tuple(_active.items()):
        if candidate == org:
            task.cancel()
