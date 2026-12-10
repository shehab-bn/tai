"""Manage the signed-in account's sessions and second factor."""
from contextlib import closing
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from tosai.core import account_mfa, audit, plans, users
from tosai.core.tenancy import STAFF_ORG
from . import identity
from .user_admin import AccountRoute

routes = APIRouter(prefix="/settings/security", route_class=AccountRoute)


class Reauthenticate(BaseModel):
    password: str = Field(max_length=1024)


class Verification(Reauthenticate):
    otp: str = Field(min_length=6, max_length=22)


def enabled(con, who):
    return bool(who.id and (getattr(plans.assigned(con, who.org_id), "account_security", False)
                            or (who.org_id == STAFF_ORG and os.getenv("TOSAI_STAFF_MFA_ENROLLMENT") == "1")))


def _session(con, request, who):
    sid = request.cookies.get(identity.COOKIE)
    current = users.session_user_in(con, sid)
    if current is None or (current.id, current.org_id) != (who.id, who.org_id):
        raise HTTPException(401, "Sign in with your web account.")
    return users._h(sid)


def _revoke_others(con, who, current):
    return con.execute("DELETE FROM sessions WHERE org_id=? AND user_id=? AND sid_hash!=?",
                       (who.org_id, who.id, current)).rowcount


@routes.get("")
def status(request: Request, who=Depends(identity.auth)):
    with closing(users._db()) as con, con:
        current = _session(con, request, who)
        active = account_mfa.active(con, who.id, who.org_id)
        now = time.time()
        sessions = con.execute("""
            SELECT sid_hash,created,expires,last_active FROM sessions
            WHERE org_id=? AND user_id=? AND expires>? AND last_active>? ORDER BY last_active DESC
        """, (who.org_id, who.id, now, now - users.SESSION_IDLE_TTL)).fetchall()
        history = []
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='audit_events'").fetchone():
            history = [item for item, in con.execute("""
                SELECT json_extract(entry, '$.ts') FROM audit_events WHERE org_id=?
                  AND json_extract(entry,'$.actor')=? AND json_extract(entry,'$.event') IN ('login','device_login')
                ORDER BY seq DESC LIMIT 20
            """, (who.org_id, who.email))]
        return {"enabled": enabled(con, who), "mfa": active, "history": history, "sessions": [
            {"current": row[0] == current, "created": row[1], "expires": row[2], "last_active": row[3]}
            for row in sessions
        ]}


@routes.post("/revoke-other-sessions")
def revoke(request: Request, who=Depends(identity.auth)):
    with closing(users._db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        current = _session(con, request, who)
        count = _revoke_others(con, who, current)
        audit.record_in(con, "other_sessions_revoked", who.email, org_id=who.org_id, count=count)
    return {"revoked": count}


def _reauthenticate(con, request, who, password):
    current = _session(con, request, who)
    row = con.execute("SELECT pw FROM users WHERE id=? AND org_id=? AND disabled=0",
                      (who.id, who.org_id)).fetchone()
    if not row or not users._check_password(password, row[0]):
        raise HTTPException(401, "Reauthentication failed.")
    return current


@routes.post("/mfa/start")
def enroll(body: Reauthenticate, request: Request, who=Depends(identity.auth)):
    with closing(users._db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not enabled(con, who):
            raise HTTPException(403, "MFA enrollment is disabled on your plan.")
        identity._throttle(request.client.host if request.client else "?")
        _reauthenticate(con, request, who, body.password)
        try:
            seed = account_mfa.start(con, who.id, who.org_id, time.time())
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
    return JSONResponse({"seed": seed}, headers={"Cache-Control": "no-store"})


@routes.post("/mfa/confirm")
def confirm(body: Verification, request: Request, who=Depends(identity.auth)):
    with closing(users._db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not enabled(con, who):
            raise HTTPException(403, "MFA enrollment is disabled on your plan.")
        identity._throttle(request.client.host if request.client else "?")
        current = _reauthenticate(con, request, who, body.password)
        account_mfa.setup(con)
        try:
            codes = account_mfa.confirm(con, who.id, who.org_id, body.otp, time.time())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        _revoke_others(con, who, current)
        audit.record_in(con, "mfa_enabled", who.email, org_id=who.org_id)
    return JSONResponse({"recovery_codes": codes}, headers={"Cache-Control": "no-store"})
