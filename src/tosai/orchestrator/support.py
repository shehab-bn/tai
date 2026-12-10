"""Internal support reports without automatic attachment of chat content."""
from contextlib import closing
from typing import Literal
from uuid import uuid4
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from . import attachment_content
from .attachment_store import cipher
from .identity import auth
from .model_admin import platform_admin
from .user_admin import AccountRoute

routes = APIRouter(route_class=AccountRoute)


class Report(BaseModel):
    category: Literal["technical", "billing", "privacy", "abuse"]
    request_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    include_note: bool = False
    note: str | None = Field(default=None, max_length=2000)


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS support_reports (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        category TEXT NOT NULL, request_id TEXT, note BLOB, created REAL NOT NULL)""")


@routes.post("/support/reports", status_code=201)
def submit(report: Report, who=Depends(auth)):
    if not who.id:
        raise HTTPException(403, "Signed-in account required.")
    details = report.note.strip() if report.include_note and report.note else ""
    if details:
        attachment_content._reject_secret(details)
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not getattr(plans.assigned(con, who.org_id), "support_reports", False):
            raise HTTPException(403, "Support reporting is disabled on your plan.")
        setup(con)
        count = con.execute("SELECT count(*) FROM support_reports WHERE org_id=? AND user_id=? AND created>?",
                            (who.org_id, who.id, time.time() - 86400)).fetchone()[0]
        if count >= 5:
            raise HTTPException(429, "Daily support report limit reached.")
        report_id = uuid4().hex
        con.execute("INSERT INTO support_reports VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (report_id, who.org_id, who.id, report.category, report.request_id,
                     cipher().encrypt(details.encode()) if details else None, time.time()))
        audit.record_in(con, "support_report_created", who.email, org_id=who.org_id, report_id=report_id,
                        category=report.category, request_id=report.request_id, includes_note=bool(details))
    return {"id": report_id}


@routes.get("/admin/support-reports")
def reports(who=Depends(platform_admin)):
    with closing(connect()) as con:
        setup(con)
        rows = list(con.execute("""
            SELECT id,org_id,category,request_id,note,created FROM support_reports ORDER BY created DESC LIMIT 100
        """))
    return [{"id": report, "org_id": org, "category": category, "request_id": request,
             "includes_note": note is not None, "created": created}
            for report, org, category, request, note, created in rows]


@routes.get("/admin/support-reports/{report_id}/note")
def read_note(report_id: str, who=Depends(platform_admin)):
    from fastapi.responses import JSONResponse

    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        row = con.execute("SELECT org_id,note FROM support_reports WHERE id=?", (report_id,)).fetchone()
        if not row or row[1] is None:
            raise HTTPException(404, "Report note unavailable.")
        value = cipher().decrypt(row[1]).decode()
        audit.record_in(con, "support_report_note_viewed", who.email, org_id=who.org_id,
                        report_id=report_id, target_org=row[0])
    return JSONResponse({"note": value}, headers={"Cache-Control": "no-store"})
