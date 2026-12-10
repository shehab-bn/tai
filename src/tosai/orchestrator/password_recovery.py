"""Single-use password recovery over an injected mail delivery boundary."""
from contextlib import closing
import hashlib
import secrets
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from tosai.core import audit, plans, users

from . import identity
from .user_admin import AccountRoute

routes = APIRouter(prefix="/auth/recovery", route_class=AccountRoute)


def mail_sender():
    """No external delivery is enabled by default."""
    return None


class RecoveryAddress(BaseModel):
    email: str = Field(max_length=254)


class RecoveryPassword(BaseModel):
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    password: str = Field(min_length=10, max_length=1024)


def _setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS account_recovery (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), digest TEXT NOT NULL UNIQUE,
        created REAL NOT NULL, expires REAL NOT NULL, credential_version TEXT NOT NULL)""")


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


@routes.post("", status_code=202)
def request_code(body: RecoveryAddress, request: Request, background: BackgroundTasks, sender=Depends(mail_sender)):
    identity._throttle(request.client.host if request.client else "?")
    if sender is None:
        return {"accepted": True}
    now = time.time()
    with closing(users._db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        _setup(con)
        row = con.execute("SELECT id,org_id,email,pw FROM users WHERE lower(trim(email))=? AND disabled=0",
                          (body.email.strip().lower(),)).fetchone()
        if not row or not getattr(plans.assigned(con, row["org_id"]), "account_security", False):
            return {"accepted": True}
        prior = con.execute("SELECT created FROM account_recovery WHERE user_id=?", (row["id"],)).fetchone()
        if prior and prior[0] > now - 60:
            return {"accepted": True}
        token = secrets.token_urlsafe(32)
        con.execute("INSERT OR REPLACE INTO account_recovery VALUES (?, ?, ?, ?, ?, ?)",
                    (row["id"], row["org_id"], _digest(token), now, now + 900, _digest(row["pw"])))
    background.add_task(_deliver, sender, row["org_id"], row["email"], token)
    return {"accepted": True}


def _deliver(sender, org, address, token):
    try:
        sender(org, address, token)
    except Exception:
        # The delivery error could contain the code.
        pass


@routes.post("/complete")
def reset(body: RecoveryPassword, request: Request):
    identity._throttle(request.client.host if request.client else "?")
    with closing(users._db()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        _setup(con)
        row = con.execute("""
            SELECT u.id,u.org_id,u.email,u.pw,r.credential_version FROM account_recovery r
            JOIN users u ON u.id=r.user_id AND u.org_id=r.org_id
            WHERE r.digest=? AND r.expires>? AND u.disabled=0
        """, (_digest(body.code), time.time())).fetchone()
        if (not row or _digest(row["pw"]) != row["credential_version"]
                or not getattr(plans.assigned(con, row["org_id"]), "account_security", False)):
            raise HTTPException(422, "Recovery code is invalid or expired.")
        users.validate_password(body.password)
        con.execute("UPDATE users SET pw=?, fails=0, locked_until=0 WHERE id=? AND org_id=?",
                    (users.hash_password(body.password), row["id"], row["org_id"]))
        con.execute("DELETE FROM sessions WHERE user_id=? AND org_id=?", (row["id"], row["org_id"]))
        con.execute("DELETE FROM account_recovery WHERE user_id=? AND org_id=?", (row["id"], row["org_id"]))
        audit.record_in(con, "account_password_reset", row["email"], org_id=row["org_id"])
    return {"reset": True}
