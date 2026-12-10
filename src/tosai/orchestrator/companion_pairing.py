"""Isolated, revocable Cloud companion pairing. No execution or file transport."""
from contextlib import closing
import hashlib
import secrets
import time
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from tosai.core import audit, org_control, plans
from tosai.core.tenancy import STAFF_ORG, connect
from . import attachment_content, device_api, identity
from .model_admin import platform_admin
from .user_admin import AccountRoute

routes = APIRouter(route_class=AccountRoute)


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS companion_pairs (
        hash TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, label TEXT NOT NULL,
        expires INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS companion_devices (
        id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, org_id INTEGER NOT NULL REFERENCES orgs(id),
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, label TEXT NOT NULL,
        expires INTEGER NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS companion_control (
        id INTEGER PRIMARY KEY CHECK(id=1), off INTEGER NOT NULL)""")


def _hash(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _eligible(con, org):
    stopped = con.execute("SELECT off FROM companion_control WHERE id=1").fetchone()
    return (org != STAFF_ORG and not (stopped and stopped[0]) and not org_control.suspended(con, org)
            and getattr(plans.assigned(con, org), "desktop_companion", False))


def _who(request, who):
    device_api._require_cloud_https(request)
    if not who.id or who.org_id == STAFF_ORG:
        raise HTTPException(403, "Client account required.")


class Pair(BaseModel):
    label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")


@routes.post("/settings/companion/pairs", status_code=201)
def offer(body: Pair, request: Request, who=Depends(identity.auth)):
    _who(request, who)
    attachment_content._reject_secret(body.label)
    code = secrets.token_urlsafe(24)
    now = int(time.time())
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not _eligible(con, who.org_id):
            raise HTTPException(403, "Desktop companion is disabled.")
        con.execute("DELETE FROM companion_pairs WHERE org_id=? AND expires<=?", (who.org_id, now))
        count = con.execute("SELECT count(*) FROM companion_pairs WHERE org_id=? AND user_id=?",
                            (who.org_id, who.id)).fetchone()[0]
        if count >= 3:
            raise HTTPException(429, "Pairing request limit reached.")
        con.execute("INSERT INTO companion_pairs VALUES (?, ?, ?, ?, ?)",
                    (_hash(code), who.org_id, who.id, body.label, now + 300))
        audit.record_in(con, "companion_pair_requested", who.email, org_id=who.org_id)
    return JSONResponse({"code": code, "expires_in": 300}, status_code=201, headers={"Cache-Control": "no-store"})


class Claim(BaseModel):
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


@routes.post("/companion/pair")
def claim(body: Claim, request: Request):
    device_api._require_cloud_https(request)
    identity._throttle(request.client.host if request.client else "?")
    token = "tcd_" + secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        record = con.execute("""
            SELECT p.org_id,p.user_id,p.label,u.email FROM companion_pairs p JOIN users u
            ON u.id=p.user_id AND u.org_id=p.org_id WHERE p.hash=? AND p.expires>? AND u.disabled=0
        """, (_hash(body.code), now)).fetchone()
        if not record or not _eligible(con, record[0]):
            raise HTTPException(401, "Pairing code unavailable.")
        org, user_id, label, actor = record
        maximum = plans.assigned(con, org).companion_devices_limit
        con.execute("DELETE FROM companion_devices WHERE org_id=? AND expires<=?", (org, now))
        active = con.execute("SELECT count(*) FROM companion_devices WHERE org_id=?", (org,)).fetchone()[0]
        if active >= maximum:
            raise HTTPException(429, "Organization device limit reached.")
        device = uuid4().hex
        con.execute("DELETE FROM companion_pairs WHERE hash=?", (_hash(body.code),))
        con.execute("INSERT INTO companion_devices VALUES (?, ?, ?, ?, ?, ?)",
                    (device, _hash(token), org, user_id, label, now + 86400 * 30))
        audit.record_in(con, "companion_paired", actor, org_id=org, device=device)
    return JSONResponse({"device": device, "token": token, "expires_in": 86400 * 30}, headers={"Cache-Control": "no-store"})


@routes.get("/companion/status")
def device_status(request: Request):
    device_api._require_cloud_https(request)
    header = request.headers.get("Authorization", "")
    token = header.removeprefix("Bearer ")
    if header == token or len(token) != 47 or not token.startswith("tcd_") or not token.isascii():
        raise HTTPException(401, "Invalid companion credential.")
    with closing(connect()) as con:
        setup(con)
        row = con.execute("""
            SELECT d.id,d.org_id FROM companion_devices d JOIN users u ON u.id=d.user_id AND u.org_id=d.org_id
            WHERE d.hash=? AND d.expires>? AND u.disabled=0
        """, (_hash(token), time.time())).fetchone()
        if not row or not _eligible(con, row[1]):
            raise HTTPException(401, "Invalid companion credential.")
        return {"device": row[0], "paired": True}


@routes.get("/settings/companion")
def devices(request: Request, who=Depends(identity.auth)):
    _who(request, who)
    with closing(connect()) as con:
        setup(con)
        rows = con.execute("SELECT id,label,expires FROM companion_devices WHERE org_id=? AND user_id=?",
                           (who.org_id, who.id))
        return {"enabled": bool(_eligible(con, who.org_id)), "devices": [
            {"id": device, "label": label, "expires": expires} for device, label, expires in rows
        ]}


@routes.delete("/settings/companion/{device}")
def revoke(device: str, request: Request, who=Depends(identity.auth)):
    _who(request, who)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not con.execute("DELETE FROM companion_devices WHERE id=? AND org_id=? AND user_id=?",
                           (device, who.org_id, who.id)).rowcount:
            raise HTTPException(404, "Device unavailable.")
        audit.record_in(con, "companion_revoked", who.email, org_id=who.org_id, device=device)
    return {"revoked": True}


@routes.put("/admin/companion/stop")
def kill_switch(body: dict[str, bool], who=Depends(platform_admin)):
    if set(body) != {"stop"}:
        raise HTTPException(422, "Set companion stop explicitly.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        con.execute("INSERT OR REPLACE INTO companion_control VALUES (1, ?)", (body["stop"],))
        if body["stop"]:
            con.execute("DELETE FROM companion_devices")
            con.execute("DELETE FROM companion_pairs")
        audit.record_in(con, "companion_stop_set", who.email, org_id=who.org_id, stopped=body["stop"])
    return {"stopped": body["stop"]}


@routes.get("/admin/companion/stop")
def current_stop(who=Depends(platform_admin)):
    with closing(connect()) as con:
        setup(con)
        setting = con.execute("SELECT off FROM companion_control WHERE id=1").fetchone()
    return {"stopped": bool(setting and setting[0])}
