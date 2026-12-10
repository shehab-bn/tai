"""Scoped terminal views for existing project check execution."""
import asyncio
import json
from contextlib import closing
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from tosai.servers.code_command_policy import PROJECT_CHECKS

from . import code_tools, state, workspace_process
from .identity import auth
from .model_admin import platform_admin
from .terminal_text import TerminalText

routes = APIRouter()
_active = {}


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS live_project_usage (
                   org_id INTEGER NOT NULL, day TEXT NOT NULL, runs INTEGER NOT NULL,
                   PRIMARY KEY (org_id, day))""")


def day():
    return datetime.now(UTC).date().isoformat()


def admit(session, project):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = plans.assigned(con, session.org_id)
        if not plan or not plan.live_project_checks:
            return False
        setup(con)
        if not con.execute("""INSERT INTO live_project_usage VALUES (?,?,1)
            ON CONFLICT(org_id,day) DO UPDATE SET runs=runs+1 WHERE runs<?
            """, (session.org_id, day(), plan.live_project_checks_per_day)).rowcount:
            raise plans.QuotaExceeded("Daily live project check limit reached.")
        audit.record_in(con, "project_live_check_started", session.user, org_id=session.org_id,
                        session=session.id, project=project)
    return True


async def run(session, args, emit, legacy_output):
    argv = args.get("argv") if isinstance(args, dict) else None
    plan = plans.current(session.org_id) if session is not None else None
    allowed_check = isinstance(argv, list) and all(isinstance(a, str) for a in argv) and tuple(argv) in PROJECT_CHECKS
    project = code_tools.project(session) if plan and plan.live_project_checks and allowed_check else None
    try:
        live = bool(project and admit(session, project[0]))
    except plans.QuotaExceeded as exc:
        return json.dumps({"error": str(exc)})
    if not live:
        return await asyncio.to_thread(code_tools.invoke, session, "run_command", args, on_output=legacy_output)

    run_id = uuid4().hex
    stop = Event()
    key = session.org_id, session.user, session.id, run_id
    token = workspace_process.CANCEL.set(stop)
    _active[key] = stop
    status = "interrupted"
    loop = asyncio.get_running_loop()
    sanitizer = TerminalText()
    sent = 0

    def output(chunk):
        nonlocal sent
        raw = sanitizer.feed(chunk).encode()[:workspace_process.OUTPUT_BYTES - sent]
        sent += len(raw)
        text = raw.decode(errors="ignore")
        if not text:
            return
        pending = asyncio.run_coroutine_threadsafe(
            emit({"type": "project_check_terminal", "run": run_id, "text": text}), loop)
        try:
            pending.result(timeout=1)
        except TimeoutError:
            pending.cancel()
            raise RuntimeError("Project check output delivery timed out.") from None

    try:
        await emit({"type": "project_check_started", "run": run_id})
        result = await asyncio.to_thread(code_tools.invoke, session, "run_command", args, on_output=output)
        value = json.loads(result)
        if "output" in value:
            value["output"] = TerminalText().feed(value["output"])
            result = json.dumps(value)
        status = "stopped" if value.get("error") == workspace_process.STOPPED else (
            "failed" if value.get("error") or value.get("exit_code", 0) else "finished")
        return result
    finally:
        stop.set()
        _active.pop(key, None)
        workspace_process.CANCEL.reset(token)
        audit.record("project_live_check_finished", session.user, org_id=session.org_id,
                     session=session.id, project=project[0], result=status)
        await emit({"type": "project_check_finished", "run": run_id, "status": status})


@routes.post("/sessions/{sid}/project-checks/{run_id}/stop")
async def stop_check(sid: str, run_id: str, who=Depends(auth)):
    key = who.org_id, who.email, sid, run_id
    stop = _active.get(key)
    if not who.id or stop is None or not state.get(sid, who.email, who.org_id):
        raise HTTPException(404, "Project check unavailable.")
    stop.set()
    audit.record("project_live_stop_requested", who.email, org_id=who.org_id, session=sid)
    return {"stopping": True}


@routes.get("/admin/live-project-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        return [{"org_id": org, "runs": runs} for org, runs in con.execute(
            "SELECT org_id,runs FROM live_project_usage WHERE day=?", (day(),))]
