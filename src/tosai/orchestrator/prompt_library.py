"""Encrypted organization and personal prompts for explicit draft insertion."""
from contextlib import closing
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from . import attachment_content
from .attachment_store import cipher
from .identity import auth
from .user_admin import AccountRoute

routes = APIRouter(prefix="/settings/prompts", route_class=AccountRoute)
_VARIABLE = re.compile(r"\{\{([a-zA-Z][a-zA-Z0-9_]{0,31})\}\}")


class Prompt(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=4096)
    organization: bool = False
    starter: bool = False


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS prompt_library (
        id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES orgs(id),
        owner INTEGER NOT NULL, title TEXT NOT NULL, contents BLOB NOT NULL,
        starter INTEGER NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS prompt_owner ON prompt_library(org_id,owner)")


def _enabled(con, who):
    plan = plans.assigned(con, who.org_id)
    if not who.id or not getattr(plan, "prompt_library", False):
        raise HTTPException(403, "Prompt library is disabled on your plan.")
    setup(con)
    return plan


@routes.get("")
def listing(who=Depends(auth)):
    with closing(connect()) as con, con:
        _enabled(con, who)
        rows = con.execute("""
            SELECT id,owner,title,contents,starter FROM prompt_library WHERE org_id=?
            AND owner IN (0, ?) ORDER BY starter DESC,title
        """, (who.org_id, who.id)).fetchall()
    if not rows:
        return []
    key = cipher()
    result = []
    for prompt_id, owner, title, encrypted, starter in rows:
        text = key.decrypt(encrypted).decode()
        result.append({"id": prompt_id, "title": title, "text": text, "organization": owner == 0,
                       "starter": bool(starter), "editable": owner != 0 or who.role == "admin",
                       "variables": list(dict.fromkeys(_VARIABLE.findall(text)))})
    return result


@routes.post("", status_code=201)
def save(body: Prompt, who=Depends(auth)):
    if body.organization and who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    if body.starter and not body.organization:
        raise HTTPException(422, "Starter prompts must be organization templates.")
    if not body.title.strip() or not body.text.strip() or len(set(_VARIABLE.findall(body.text))) > 12:
        raise HTTPException(422, "Enter a title and prompt with up to twelve variables.")
    attachment_content._reject_secret(body.title)
    attachment_content._reject_secret(body.text)
    scope = 0 if body.organization else who.id
    prompt_id = uuid4().hex
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plan = _enabled(con, who)
        total = con.execute("SELECT count(*) FROM prompt_library WHERE org_id=? AND owner=?",
                            (who.org_id, scope)).fetchone()[0]
        if total >= plan.saved_prompts_limit:
            raise HTTPException(429, "Prompt library limit reached.")
        con.execute("INSERT INTO prompt_library VALUES (?, ?, ?, ?, ?, ?)",
                    (prompt_id, who.org_id, scope, body.title.strip(), cipher().encrypt(body.text.encode()), body.starter))
        audit.record_in(con, "prompt_saved", who.email, org_id=who.org_id, prompt_id=prompt_id, organization=body.organization)
    return {"id": prompt_id}


@routes.delete("/{prompt_id}")
def forget(prompt_id: str, who=Depends(auth)):
    if not who.id:
        raise HTTPException(403, "Signed-in account required.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        changed = con.execute("""DELETE FROM prompt_library WHERE org_id=? AND id=?
                                AND (owner=? OR (owner=0 AND ?))""",
                              (who.org_id, prompt_id, who.id, who.role == "admin")).rowcount
        if not changed:
            raise HTTPException(404, "No such prompt.")
        audit.record_in(con, "prompt_deleted", who.email, org_id=who.org_id, prompt_id=prompt_id)
    return {"deleted": True}
