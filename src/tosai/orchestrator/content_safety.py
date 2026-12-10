"""Organization suspension and optional latest-message moderation."""
import asyncio
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from tosai.core import audit, org_control, plans
from tosai.core.tenancy import STAFF_ORG, connect
from .model_admin import platform_admin

routes = APIRouter(prefix="/admin/content-safety")


def moderation_backend():
    """Production transport is disabled pending provider review."""
    return None


async def check(who, text):
    if not getattr(plans.current(who.org_id), "content_moderation", False):
        return
    if len(text.encode()) > 12000:
        raise HTTPException(413, "Content review input is too large.")
    from .attachment_content import _reject_secret

    _reject_secret(text)
    backend = moderation_backend()
    if backend is None:
        raise HTTPException(503, "Content review is unavailable.")
    try:
        async with asyncio.timeout(5):
            allowed = await backend(text)
        if type(allowed) is not bool:
            raise ValueError
    except Exception:
        audit.record("content_review", who.email, org_id=who.org_id, result="error")
        raise HTTPException(503, "Content review is unavailable.") from None
    audit.record("content_review", who.email, org_id=who.org_id, result="allowed" if allowed else "refused")
    if not allowed:
        raise HTTPException(422, "This message cannot be sent under the usage policy.")


class Suspension(BaseModel):
    suspended: bool


@routes.get("/orgs")
def organizations(who=Depends(platform_admin)):
    with closing(connect()) as con:
        org_control.setup(con)
        rows = con.execute("""SELECT o.id,o.name,COALESCE(s.suspended,0) FROM orgs o
                            LEFT JOIN org_suspensions s ON s.org_id=o.id WHERE o.id!=? ORDER BY o.name""",
                           (STAFF_ORG,))
        return [{"id": key, "name": label, "suspended": bool(flag)} for key, label, flag in rows]


@routes.put("/orgs/{org}")
async def suspend(org: int, body: Suspension, who=Depends(platform_admin)):
    if org == STAFF_ORG:
        raise HTTPException(403, "Staff access cannot be suspended here.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        org_control.setup(con)
        if not con.execute("SELECT 1 FROM orgs WHERE id=?", (org,)).fetchone():
            raise HTTPException(404, "Organization unavailable.")
        con.execute("INSERT OR REPLACE INTO org_suspensions VALUES (?, ?)", (org, body.suspended))
        if body.suspended:
            con.execute("DELETE FROM sessions WHERE org_id=?", (org,))
        audit.record_in(con, "organization_suspension_set", who.email, org_id=who.org_id,
                        target_org=org, suspended=body.suspended)
    if body.suspended:
        from . import research_api, turn_stop

        turn_stop.cancel_organization(org)
        research_api.cancel_organization(org)
    return {"suspended": body.suspended}
