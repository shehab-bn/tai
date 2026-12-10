"""HTTP API for the web dashboard.

Browser writes authenticated by cookie require X-TosAI: 1 for CSRF protection.
Scripts may use bearer tokens. Authenticated identities supply the role.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from importlib.metadata import version
from functools import partial
from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from tosai.core import audit, plans, users
from tosai.core.policy import Risk, classify_command, role_max_risk
from tosai.core.registry import load_servers
from tosai.core.settings import require_cloud_isolation
from tosai.core.tenancy import STAFF_ORG

from . import account_security, answer_style, chat_library, client_api, companion_pairing, content_safety, data_rights, display_admin, display_models, localization, observability, password_recovery, plugin_bundles, prompt_library, public_events, skill_catalog, spend_admin, support, turn_stop
from . import brain_admin, research_api, connector_catalog, image_api, tts_api, voice_api, schedules, schedule_runner, artifacts, chat_shares, project_live, attachment_api, attachment_prompt, memory, personalization, web_admin
from . import audit_view, chat_turn, event_stream, identity, model_admin, model_catalog, plan_admin, provider_health, state, user_admin
from . import client_credentials, client_host_keys, client_servers, repo_import, workspace_api, workspaces
from . import code_changes, code_tools, device_api, projects, router
from .agent import CLOUD_SYSTEM_PROMPT, ApprovalRequest, Session
from .identity import auth, staff_tools

APPROVAL_TIMEOUT = 600


_waiters: dict[str, asyncio.Future] = {}
_turns: set[asyncio.Task] = set()


async def _web_approver(req: ApprovalRequest, org_id: int = STAFF_ORG) -> tuple[bool, str]:
    fut: asyncio.Future = asyncio.get_running_loop().create_future()
    state.add_approval(req, APPROVAL_TIMEOUT, org_id)
    _waiters[req.id] = fut
    try:
        return await asyncio.wait_for(fut, APPROVAL_TIMEOUT)
    except asyncio.CancelledError:
        state.interrupt_approval(req.id, org_id)
        raise
    except asyncio.TimeoutError:
        return False, "timeout"
    finally:
        _waiters.pop(req.id, None)
        state.remove_approval(req.id, org_id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_cloud_isolation()
    if not identity.tokens() and not users.has_users():
        raise RuntimeError("no way to sign in: add a user (`tosai user add`) or set TOSAI_API_TOKENS")
    with state.active_api():
        research_api.recover()
        health = asyncio.create_task(provider_health.run())
        expiry = asyncio.create_task(workspaces.expire_idle())
        recurring = asyncio.create_task(schedule_runner.loop())
        retention = asyncio.create_task(data_rights.loop())
        try:
            yield
        finally:
            health.cancel()
            expiry.cancel()
            recurring.cancel()
            retention.cancel()
            turns = tuple(_turns)
            for task in turns:
                task.cancel()
            await research_api.shutdown()
            await asyncio.gather(health, expiry, recurring, retention, *turns, return_exceptions=True)


app = FastAPI(title="TosAI", lifespan=lifespan)
app.add_middleware(observability.RequestTelemetry)
app.include_router(observability.routes)
app.include_router(identity.routes)
app.include_router(account_security.routes)
app.include_router(answer_style.routes)
app.include_router(chat_library.routes)
app.include_router(password_recovery.routes)
app.include_router(prompt_library.routes)
app.include_router(skill_catalog.routes)
app.include_router(plugin_bundles.routes)
app.include_router(companion_pairing.routes)
app.include_router(localization.routes)
app.include_router(data_rights.routes)
app.include_router(client_api.routes)
app.include_router(support.routes)
app.include_router(content_safety.routes)
app.include_router(device_api.routes)
app.include_router(projects.routes)
app.include_router(model_admin.routes)
app.include_router(web_admin.routes)
app.include_router(personalization.routes)
app.include_router(memory.routes)
app.include_router(artifacts.routes)
app.include_router(chat_shares.routes)
app.include_router(project_live.routes)
app.include_router(schedules.routes)
app.include_router(voice_api.routes)
app.include_router(tts_api.routes)
app.include_router(image_api.routes)
app.include_router(connector_catalog.routes)
app.include_router(brain_admin.routes)
app.include_router(spend_admin.routes)
app.include_router(display_admin.routes)
app.include_router(turn_stop.routes)
app.include_router(research_api.routes)
app.include_router(plan_admin.routes)
app.include_router(workspace_api.routes)
app.include_router(attachment_api.routes)
app.include_router(repo_import.routes)
app.include_router(client_servers.routes)
app.include_router(client_credentials.routes)
app.include_router(client_host_keys.routes)
app.include_router(user_admin.routes(auth))


class NewSession(BaseModel):
    profile: str = "default"
    project_id: str | None = None


class Msg(BaseModel):
    text: str
    profile: str | None = None
    code_mode: bool = True
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)


class Decision(BaseModel):
    approve: bool


def _own(sid: str, who) -> Session:
    s = state.get(sid, who.email, who.org_id)
    if s is None:
        raise HTTPException(404, "no such session")
    return s


def _validate_profile(profile: str, who) -> None:
    plan = plans.current(who.org_id)
    if profile.startswith(display_models.PREFIX):
        if display_models.resolve(who.org_id, profile) is None:
            raise HTTPException(403, "This model tier is unavailable on your organization's plan.")
        return
    if plan and (getattr(plan, "display_models", False) or profile not in plan.routes):
        raise HTTPException(403, "This model route is unavailable on your organization's plan.")
    if profile.startswith(model_catalog.PREFIX):
        if not any(r["profile"] == profile for r in model_catalog.available_routes()):
            raise HTTPException(422, "Model route is unavailable")
    elif staff_tools(who):
        if profile not in router.cfg().get("profiles", {}):
            raise HTTPException(422, "Unknown model profile")
    elif profile != "default":
        raise HTTPException(422, "Only the default model is available")

@app.post("/sessions")
async def new_session(body: NewSession, who=Depends(device_api.chat_auth)):
    _validate_profile(body.profile, who)
    s = Session(user=who.email, role=who.role, profile=body.profile, org_id=who.org_id)
    if not staff_tools(who):
        s.messages = [{"role": "system", "content": CLOUD_SYSTEM_PROMPT}]
    if body.project_id is not None:
        projects.require_projects(who)
    try:
        state.create(s, body.project_id)
    except KeyError:
        raise HTTPException(404, "No such project") from None
    return {"id": s.id, "role": s.role}


@app.post("/sessions/{sid}/messages", status_code=202)
async def send(sid: str, body: Msg, who=Depends(device_api.chat_auth)):
    s = _own(sid, who)
    await content_safety.check(who, body.text)
    if role_max_risk(who.role) < role_max_risk(s.role):
        s.role = who.role
    try:
        if body.profile is not None:
            _validate_profile(body.profile, who)
            s.profile = body.profile
        options = {}
        choice = None
        display_enabled = getattr(plans.current(who.org_id), "display_models", False)
        if s.profile.startswith(display_models.PREFIX) or display_enabled:
            code = body.code_mode and bool(code_tools.project(s))
            choice = display_models.resolve(who.org_id, s.profile, text=body.text, code=code)
            if choice is None:
                raise HTTPException(403, "Choose a model tier available for this chat.")
            options = {"display_choice": choice, "display_code": code}
        if body.attachment_ids or any(m.get("attachment_ids") for m in s.messages):
            current = {"role": "user", "content": body.text, "attachment_ids": body.attachment_ids}
            profile = choice.tier.route if choice else s.profile
            if not staff_tools(who) and not profile.startswith(router.MANAGED_PREFIX):
                profile = router.CLIENT_PROFILE
            _, tokens, _, _, _ = attachment_prompt.for_route(
                who, sid, [*s.messages, current], current, profile, **({"strict_route": True} if choice else {}),
            )
            options.update(attachment_ids=body.attachment_ids,
                           input_estimate=tokens + (len(body.text.encode()) + 3) // 4)
        started = state.start(sid, body.text, who.org_id, profile=body.profile, **options)
    except router.fallback.RouteUnavailable as exc:
        raise HTTPException(422, str(exc)) from None
    except plans.QuotaExceeded as exc:
        raise HTTPException(429, str(exc)) from None
    if not started:
        raise HTTPException(409, "session is busy")
    approver = partial(_web_approver, org_id=who.org_id)
    task = turn_stop.start(who.org_id, sid, chat_turn.run(
        s, body.text, approver, enable_tools=staff_tools(who), code_mode=body.code_mode,
        **({"attachment_ids": body.attachment_ids} if body.attachment_ids else {}),
        **({"display_choice": choice} if choice else {}),
    ))
    _turns.add(task)
    task.add_done_callback(_turns.discard)
    return {"accepted": True}


@app.get("/sessions/{sid}/events")
async def events(sid: str, after: int = 0, who=Depends(device_api.chat_auth)):
    _own(sid, who)
    batch = state.events(sid, after, who.org_id)
    return batch if who.platform_admin else public_events.visible(batch)


@app.get("/sessions/{sid}/stream")
async def stream_events(
    sid: str, request: Request, after: int = 0, last_event_id: int | None = Header(None), who=Depends(device_api.chat_auth),
):
    _own(sid, who)
    def authorize():
        current = device_api.chat_auth(request, request.headers.get("authorization", ""))
        if (current.id, current.email, current.org_id) != (who.id, who.email, who.org_id):
            raise HTTPException(401, "session identity changed")
        return current

    return event_stream.response(sid, after if last_event_id is None else last_event_id, authorize, who.org_id)


@app.get("/approvals")
async def approvals(who=Depends(auth)):
    mine = role_max_risk(who.role)
    return [r.__dict__ for r in state.approvals(org_id=who.org_id) if r.tool != code_changes.CHECK_TOOL and Risk[r.risk.upper()] <= mine and (r.tool not in code_changes.OWNER_APPROVAL_TOOLS
            or state.get(r.session, who.email, who.org_id) is not None)]


@app.post("/approvals/{aid}")
async def decide(aid: str, body: Decision, who=Depends(auth)):
    fut = _waiters.get(aid)
    req = next(iter(state.approvals(aid, org_id=who.org_id)), None)
    if req is None or req.tool == code_changes.CHECK_TOOL or fut is None or fut.done():
        raise HTTPException(404, "no such pending approval")
    if req.tool in code_changes.OWNER_APPROVAL_TOOLS:
        _own(req.session, who)
    if Risk[req.risk.upper()] > role_max_risk(who.role):
        raise HTTPException(403, "your role cannot approve this risk level")
    state.remove_approval(aid, who.org_id)
    fut.set_result((body.approve, who.email))
    return {"ok": True}


@app.get("/sessions/{sid}/project-files")
def project_files(sid: str, view: Literal["tree", "file"] = "tree", path: str = "",
                  start: int = 1, end: int | None = None, who=Depends(auth)):
    session = _own(sid, who)
    tool = "list_dir" if view == "tree" else "read_file"
    result = json.loads(code_tools.invoke(session, tool, {"path": path, "start": start, "end": end}
                                         if view == "file" else {"path": path}))
    if "error" in result:
        raise HTTPException(404, result["error"])
    return result


@app.post("/sessions/{sid}/project-edits/{change_id}/undo", status_code=204)
async def undo_project_edit(sid: str, change_id: str, who=Depends(auth)):
    session = _own(sid, who)
    if role_max_risk(who.role) < Risk.CHANGE:
        raise HTTPException(403, "Your role cannot undo edits.")
    path = await asyncio.to_thread(code_changes.undo, session, change_id)
    state.append(sid, {"type": "project_edit_undone", "change": change_id, "path": path}, who.org_id)
    event_stream.notify(sid, who.org_id)


@app.get("/audit")
def audit_tail(
    n: int = 50,
    user: str = "",
    server: str = "",
    risk: Literal["read", "change", "destructive", "denied"] | None = None,
    start: date | None = None,
    end: date | None = None,
    export: bool = False,
    who=Depends(auth),
):
    if who.role != "admin":
        raise HTTPException(403, "admin only")
    if start and end and start > end:
        raise HTTPException(422, "Start date must be on or before end date")
    ok, _, msg = audit.verify(org_id=who.org_id)
    records = audit_view.matching_records(user, server, risk, start, end, org_id=who.org_id)
    payload = {"chain_ok": ok, "message": msg, "records": records if export else records[-n:]}
    headers = {"Cache-Control": "no-store"}
    if export:
        headers["Content-Disposition"] = 'attachment; filename="tosai-audit.json"'
    return JSONResponse(payload, headers=headers)


@app.get("/health")
async def health():
    return {"ok": True}

@app.get("/version")
def release_version():
    return {"version": version("tosai")}



@app.get("/sessions")
async def list_sessions(who=Depends(device_api.chat_auth)):
    return state.chats(who.email, who.org_id)


@app.get("/servers")
async def servers(who=Depends(auth)):
    if not staff_tools(who):
        return []
    return [{"id": s.id, "name": s.name, "host": s.host, "port": s.port, "role": s.role}
            for s in load_servers().values()]


class Cmd(BaseModel):
    command: str


@app.post("/policy/check")
async def policy_check(body: Cmd, who=Depends(auth)):
    v = classify_command(body.command)
    return {"risk": v.risk.name.lower(), "reason": v.reason}
