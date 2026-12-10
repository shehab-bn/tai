"""Organization-owned SSH identities. API responses contain public material only."""
import os
from typing import Literal

import asyncssh
from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, HTTPException

from tosai.core import audit

from .client_servers import server_db
from .identity import auth

routes = APIRouter(prefix="/client/server-key")


def cipher():
    try:
        return Fernet(os.environ["TOSAI_SSH_MASTER_KEY"].encode("ascii"))
    except (KeyError, ValueError):
        raise HTTPException(503, "SSH credential encryption is unavailable") from None


def setup_credentials(con):
    con.execute("""CREATE TABLE IF NOT EXISTS client_server_keys (
        org_id INTEGER PRIMARY KEY REFERENCES orgs(id),
        public_key TEXT NOT NULL,
        ciphertext BLOB NOT NULL)""")
    con.execute("PRAGMA secure_delete = ON")


def require_admin(who):
    if who.role != "admin":
        raise HTTPException(403, "Organization admin required")


@routes.get("")
def public_key(who=Depends(auth)):
    require_admin(who)
    with server_db(who) as (con, _):
        setup_credentials(con)
        row = con.execute("SELECT public_key FROM client_server_keys WHERE org_id = ?", (who.org_id,)).fetchone()
        return {"public_key": row[0] if row else None}


@routes.post("/{action}")
def generate(action: Literal["generate", "rotate"], who=Depends(auth)):
    with server_db(who, write=True) as (con, _):
        setup_credentials(con)
        if not con.execute("SELECT 1 FROM client_servers WHERE org_id = ? LIMIT 1", (who.org_id,)).fetchone():
            raise HTTPException(409, "Register a server first")
        exists = con.execute("SELECT 1 FROM client_server_keys WHERE org_id = ?", (who.org_id,)).fetchone()
        if bool(exists) != (action == "rotate"):
            raise HTTPException(409, "Key state does not permit this action")
        encryption = cipher()
        key = asyncssh.generate_private_key("ssh-ed25519")
        public = key.export_public_key().decode("ascii").strip()
        encrypted = encryption.encrypt(key.export_private_key())
        con.execute("""INSERT INTO client_server_keys VALUES (?, ?, ?)
            ON CONFLICT(org_id) DO UPDATE SET public_key=excluded.public_key, ciphertext=excluded.ciphertext""",
            (who.org_id, public, encrypted))
    audit.record(f"client_server_key_{action}", who.email, org_id=who.org_id)
    return {"public_key": public}


@routes.delete("")
def revoke(who=Depends(auth)):
    with server_db(who, write=True, require_plan=False) as (con, _):
        setup_credentials(con)
        result = con.execute("DELETE FROM client_server_keys WHERE org_id = ?", (who.org_id,))
        if not result.rowcount:
            raise HTTPException(404, "SSH key not found")
    audit.record("client_server_key_revoked", who.email, org_id=who.org_id)
    return {"ok": True}
