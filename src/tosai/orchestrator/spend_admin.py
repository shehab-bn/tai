"""Platform controls for paid-provider budget admission."""
from contextlib import closing
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit, spend
from tosai.core.tenancy import connect
from .model_admin import platform_admin

routes = APIRouter(prefix="/admin/spend")


class Pause(BaseModel):
    paused: bool


class Caps(BaseModel):
    monthly: int | None = Field(default=None, ge=0, le=10**12)
    daily: int | None = Field(default=None, ge=0, le=10**12)


@routes.get("")
def status(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        spend.setup(con)
        orgs = []
        for org, label, monthly, daily in con.execute("""
            SELECT orgs.id, name, monthly, daily FROM orgs
            LEFT JOIN spend_caps ON spend_caps.org_id=orgs.id ORDER BY name
        """):
            used = spend.totals(con, org, time.time())
            orgs.append({"id": org, "label": label, "monthly": monthly, "daily": daily, "used": used,
                         "warning": monthly is not None and used * 5 >= monthly * 4})
        return {"paused": spend.paused(con), "orgs": orgs}


@routes.put("")
def switch(body: Pause, who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        spend.setup(con)
        con.execute("INSERT OR REPLACE INTO paid_switch VALUES (1, ?)", (int(body.paused),))
        audit.record_in(con, "paid_provider_pause_set", who.email, org_id=who.org_id, paused=body.paused)
    return {"paused": body.paused}


@routes.put("/{org}")
def save_caps(org: int, body: Caps, who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        spend.setup(con)
        if not con.execute("SELECT 1 FROM orgs WHERE id=?", (org,)).fetchone():
            raise HTTPException(404, "Organization unavailable.")
        con.execute("INSERT OR REPLACE INTO spend_caps VALUES (?, ?, ?)", (org, body.monthly, body.daily))
        audit.record_in(con, "spend_caps_set", who.email, org_id=who.org_id, target_org=org, **body.model_dump())
    return body
