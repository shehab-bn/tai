"""Scoped language preferences using a closed language catalog."""
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from .identity import auth

routes = APIRouter(prefix="/settings/language")
_ANSWER = {"en": "English", "bn": "Bangla"}


class Preferences(BaseModel):
    locale: Literal["en", "bn"] = "en"
    answer: Literal["auto", "en", "bn"] = "auto"


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS account_languages (
        org_id INTEGER NOT NULL REFERENCES orgs(id), user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        locale TEXT NOT NULL, answer TEXT NOT NULL, PRIMARY KEY(org_id,user_id))""")


def _query(con, org_id, user_id):
    _setup(con)
    row = con.execute("SELECT locale,answer FROM account_languages WHERE org_id=? AND user_id=?",
                      (org_id, user_id)).fetchone()
    return Preferences(locale=row[0], answer=row[1]) if row else Preferences()


@routes.get("")
def get(who=Depends(auth)):
    with closing(connect()) as con:
        if not who.id or not getattr(plans.assigned(con, who.org_id), "localization", False):
            return {"enabled": False, **Preferences().model_dump()}
        return {"enabled": True, **_query(con, who.org_id, who.id).model_dump()}


@routes.put("")
def save(value: Preferences, who=Depends(auth)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        if not who.id or not getattr(plans.assigned(con, who.org_id), "localization", False):
            raise HTTPException(403, "Language preferences are disabled on your plan.")
        _setup(con)
        con.execute("INSERT OR REPLACE INTO account_languages VALUES (?, ?, ?, ?)",
                    (who.org_id, who.id, value.locale, value.answer))
        audit.record_in(con, "language_preferences_saved", who.email, org_id=who.org_id,
                        locale=value.locale, answer_language=value.answer)
    return {"enabled": True, **value.model_dump()}


def instruction(org_id, email):
    with closing(connect()) as con:
        row = con.execute("SELECT id FROM users WHERE org_id=? AND email=? AND disabled=0", (org_id, email)).fetchone()
        if row:
            answer = _query(con, org_id, row[0]).answer
            if answer in _ANSWER:
                return f"Prefer {_ANSWER[answer]} for your answer unless the user asks for a different language."
    return ""
