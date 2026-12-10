"""Revocable organization keys for a bounded, chat-only API."""
import asyncio
from contextlib import closing
from dataclasses import dataclass
import hashlib
import re
import secrets
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from tosai.core import audit, org_control, plans, spend
from tosai.core.tenancy import STAFF_ORG, connect
from . import client_api_stream, display_models, model_catalog, router
from .identity import auth
from .user_admin import AccountRoute

routes = APIRouter(route_class=AccountRoute)
_KEY = re.compile(r"^tai_[a-zA-Z0-9_-]{43}$")
_active = set()


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS client_api_keys (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        digest TEXT NOT NULL UNIQUE, label TEXT NOT NULL, hint TEXT NOT NULL,
        created REAL NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS client_api_usage (
        org_id INTEGER NOT NULL REFERENCES orgs(id), key_id TEXT NOT NULL, created REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS client_api_org_usage ON client_api_usage(org_id,created)")


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _admin(who):
    if not who.id or who.org_id == STAFF_ORG or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    return who


class Create(BaseModel):
    label: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 ._-]{0,47}$")


@routes.get("/settings/client-api")
def list_keys(who=Depends(auth)):
    _admin(who)
    with closing(connect()) as con:
        setup(con)
        rows = con.execute("""SELECT id,label,hint,created FROM client_api_keys
                              WHERE org_id=? ORDER BY created""", (who.org_id,))
        return {"enabled": bool(getattr(plans.assigned(con, who.org_id), "client_api", False)),
                "keys": [{"id": key_id, "label": label, "hint": hint, "created": created}
                         for key_id, label, hint, created in rows]}


@routes.post("/settings/client-api", status_code=201)
def issue(form: Create, who=Depends(auth)):
    from fastapi.responses import JSONResponse

    _admin(who)
    token = "tai_" + secrets.token_urlsafe(32)
    key_id = uuid4().hex
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        spend.setup(con)
        if not getattr(plans.assigned(con, who.org_id), "client_api", False):
            raise HTTPException(403, "Client API is disabled on your plan.")
        if None in spend.caps(con, who.org_id):
            raise HTTPException(403, "Set monthly and daily spend limits before issuing a client key.")
        if con.execute("SELECT count(*) FROM client_api_keys WHERE org_id=?", (who.org_id,)).fetchone()[0] >= 10:
            raise HTTPException(429, "Client key limit reached.")
        con.execute("INSERT INTO client_api_keys VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key_id, who.org_id, who.id, _hash(token), form.label, token[-4:], time.time()))
        audit.record_in(con, "client_api_issued", who.email, org_id=who.org_id, credential_id=key_id)
    return JSONResponse({"id": key_id, "secret": token}, status_code=201, headers={"Cache-Control": "no-store"})


@routes.delete("/settings/client-api/{key_id}")
def revoke(key_id: str, who=Depends(auth)):
    _admin(who)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not con.execute("DELETE FROM client_api_keys WHERE id=? AND org_id=?", (key_id, who.org_id)).rowcount:
            raise HTTPException(404, "Credential unavailable.")
        audit.record_in(con, "client_api_revoked", who.email, org_id=who.org_id, credential_id=key_id)
    return {"revoked": True}


@dataclass(frozen=True)
class Scope:
    id: str
    org: int
    actor: str


def _scope(con, request):
    authorization = request.headers.get("Authorization", "")
    token = authorization.removeprefix("Bearer ")
    if token == authorization or len(token) != 47 or not _KEY.fullmatch(token):
        raise HTTPException(401, "Invalid API credential.")
    setup(con)
    row = con.execute("""SELECT k.id,k.org_id,u.email FROM client_api_keys k
        JOIN users u ON u.id=k.user_id AND u.org_id=k.org_id
        WHERE k.digest=? AND u.disabled=0 AND u.role='admin'""", (_hash(token),)).fetchone()
    if row is None or row[1] == STAFF_ORG or org_control.suspended(con, row[1]):
        raise HTTPException(401, "Invalid API credential.")
    if not getattr(plans.assigned(con, row[1]), "client_api", False):
        raise HTTPException(403, "Client API is disabled on your plan.")
    return Scope(*row)


@routes.get("/v1/usage")
def usage(request: Request):
    with closing(connect()) as con:
        scope = _scope(con, request)
        count = con.execute("SELECT count(*) FROM client_api_usage WHERE org_id=? AND key_id=? AND created>=?",
                            (scope.org, scope.id, plans.month_start(time.time()))).fetchone()[0]
    return {"request_count": count}


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class Completion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=96)
    messages: list[Message] = Field(min_length=1, max_length=32)
    stream: bool = False
    max_tokens: int = Field(default=512, ge=1, le=2048)

    @field_validator("messages")
    @classmethod
    def bounded(cls, messages):
        if messages[-1].role != "user" or sum(len(item.content.encode()) for item in messages) > 24000:
            raise ValueError("Invalid chat size or final message")
        return messages


def _admit(request, body):
    timestamp = time.time()
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        scope = _scope(con, request)
        plan = plans.assigned(con, scope.org)
        spend.setup(con)
        if None in spend.caps(con, scope.org):
            raise HTTPException(403, "Client API spending limits are unavailable.")
        tier = None
        profile = body.model
        if getattr(plan, "display_models", False):
            selected = display_models.pick(con, scope.org, body.model, text=body.messages[-1].content)
            if selected is None:
                raise HTTPException(403, "Model is outside your plan.")
            tier, profile = selected.tier, selected.tier.route
            display_models.admit(con, scope.org, selected)
        if profile not in plan.routes or not profile.startswith(router.MANAGED_PREFIX):
            raise HTTPException(403, "Model is outside your plan.")
        if scope.id in _active:
            raise HTTPException(429, "This key already has a response in progress.")
        con.execute("DELETE FROM client_api_usage WHERE org_id=? AND created<?", (scope.org, plans.month_start(timestamp)))
        count = con.execute("SELECT count(*) FROM client_api_usage WHERE org_id=? AND created>=?",
                            (scope.org, timestamp - 60)).fetchone()[0]
        if count >= min(plan.requests_per_minute, 60):
            raise HTTPException(429, "Client API request limit reached.")
        daily = con.execute("SELECT count(*) FROM client_api_usage WHERE org_id=? AND created>=?",
                            (scope.org, timestamp - timestamp % 86400)).fetchone()[0]
        if daily >= plan.client_api_daily:
            raise HTTPException(429, "Daily client API request limit reached.")
        con.execute("INSERT INTO client_api_usage VALUES (?, ?, ?)", (scope.org, scope.id, timestamp))
        return scope, profile, tier


async def _complete(scope, profile, tier, body, publish=None):
    from types import SimpleNamespace
    from . import content_safety

    await content_safety.check(SimpleNamespace(org_id=scope.org, email=scope.actor), body.messages[-1].content)
    with closing(connect()) as con:
        current = con.execute("""SELECT 1 FROM client_api_keys k JOIN users u
            ON u.id=k.user_id AND u.org_id=k.org_id WHERE k.id=? AND k.org_id=?
            AND u.email=? AND u.disabled=0 AND u.role='admin'""", (scope.id, scope.org, scope.actor)).fetchone()
        plan = plans.assigned(con, scope.org)
        if (not current or org_control.suspended(con, scope.org) or not getattr(plan, "client_api", False)
                or profile not in plan.routes):
            raise HTTPException(403, "Client key or route is no longer available.")
    chain = model_catalog.route_entries(profile.removeprefix(router.MANAGED_PREFIX), tools=False)
    messages = [{"role": "system", "content": "Respond to the user. You have no tools."},
                *[item.model_dump() for item in body.messages]]
    plans.check_token_budget(scope.org, router.request_tokens(messages, []))
    maximum = min(body.max_tokens, tier.max_output_tokens) if tier else body.max_tokens
    reply, _ = await router.managed_complete(chain, messages, [], profile, max_tokens=maximum,
                                             identity=(scope.org, scope.actor), on_text=publish, require_spend_caps=True)
    if getattr(reply, "tool_calls", None):
        raise router.fallback.RouteUnavailable("Tool calls are unavailable.")
    return reply.content


@routes.post("/v1/chat/completions")
async def completions(request: Request):
    payload = bytearray()
    try:
        async with asyncio.timeout(10):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > 65536:
                    raise HTTPException(413, "Client API request is too large.")
                payload.extend(chunk)
        body = Completion.model_validate_json(payload)
    except TimeoutError:
        raise HTTPException(408, "Client API body timed out.") from None
    except ValueError:
        raise HTTPException(422, "Invalid chat-only request.") from None
    try:
        scope, profile, tier = _admit(request, body)
    except plans.QuotaExceeded as exc:
        raise HTTPException(429, str(exc)) from None
    identifier = "chatcmpl-" + uuid4().hex
    if body.stream:
        async def complete(publish):
            return await _complete(scope, profile, tier, body, publish)

        return StreamingResponse(client_api_stream.stream(scope, body.model, identifier, _active, complete),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
    _active.add(scope.id)
    try:
        text = await _complete(scope, profile, tier, body)
        return client_api_stream.envelope(identifier, body.model, text=text)
    except plans.QuotaExceeded as exc:
        raise HTTPException(429, str(exc)) from None
    except router.fallback.RouteUnavailable:
        raise HTTPException(503, "The selected model could not answer.") from None
    finally:
        _active.discard(scope.id)


