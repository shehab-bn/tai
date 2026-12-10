"""Discover and confirm the host key for an immutable server registration."""
import asyncio
from uuid import UUID

import asyncssh
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from tosai.core import audit
from tosai.servers.client_destinations import check_destination
from tosai.servers.client_limits import LimitReached, reserve

from .client_credentials import require_admin
from .client_servers import server_db
from .identity import auth

routes = APIRouter(prefix="/client/servers")


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")


def setup_pins(con):
    con.execute("""CREATE TABLE IF NOT EXISTS client_host_keys (
        org_id INTEGER NOT NULL,
        server_id TEXT NOT NULL,
        public_key BLOB NOT NULL,
        fingerprint TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (org_id, server_id),
        FOREIGN KEY (org_id, server_id) REFERENCES client_servers(org_id, id) ON DELETE CASCADE)""")


def registered_destination(con, org_id, server_id):
    return con.execute("SELECT host, port, username FROM client_servers WHERE org_id = ? AND id = ?",
                       (org_id, str(server_id))).fetchone()


async def discover_host_key(host, port):
    check_destination(host)
    async with asyncio.timeout(5):
        options = asyncssh.SSHClientConnectionOptions(
            config=None, client_keys=None, agent_path=None, gss_host=None)
        return await asyncssh.get_server_host_key(host, port, config=None, options=options)


@routes.post("/{server_id}/host-key/discover")
async def discover(server_id: UUID, who=Depends(auth)):
    require_admin(who)
    with server_db(who) as (con, _):
        destination = registered_destination(con, who.org_id, server_id)
    if destination is None:
        raise HTTPException(404, "Server not found")
    try:
        check_destination(destination[0])
        with reserve(who.org_id, "discovery", 1, 10):
            key = await discover_host_key(*destination[:2])
    except LimitReached as error:
        raise HTTPException(429, str(error)) from None
    except PermissionError as error:
        raise HTTPException(403, str(error)) from None
    except (asyncssh.Error, OSError, TimeoutError):
        raise HTTPException(502, "Could not obtain the server host key") from None
    if key is None:
        raise HTTPException(502, "Server did not provide a host key")
    key_bytes = key.export_public_key()
    fingerprint = key.get_fingerprint()
    scope = (who.org_id, str(server_id))
    with server_db(who, write=True) as (con, _):
        if registered_destination(con, who.org_id, server_id) != destination:
            raise HTTPException(404, "Server not found")
        setup_pins(con)
        previous = con.execute("""SELECT public_key, confirmed FROM client_host_keys
            WHERE org_id = ? AND server_id = ?""", scope).fetchone()
        if previous and previous[1] and previous[0] != key_bytes:
            raise HTTPException(409, "Server host key has changed")
        con.execute("""INSERT INTO client_host_keys (org_id, server_id, public_key, fingerprint)
            VALUES (?, ?, ?, ?) ON CONFLICT(org_id, server_id) DO UPDATE SET
            public_key=excluded.public_key, fingerprint=excluded.fingerprint WHERE confirmed=0""",
            (*scope, key_bytes, fingerprint))
    return {"fingerprint": fingerprint, "confirmed": bool(previous and previous[1])}


@routes.post("/{server_id}/host-key/confirm")
def confirm(server_id: UUID, body: Confirmation, who=Depends(auth)):
    with server_db(who, write=True) as (con, _):
        if registered_destination(con, who.org_id, server_id) is None:
            raise HTTPException(404, "Server not found")
        setup_pins(con)
        result = con.execute("""UPDATE client_host_keys SET confirmed=1
            WHERE org_id = ? AND server_id = ? AND fingerprint = ?""",
            (who.org_id, str(server_id), body.fingerprint))
        if not result.rowcount:
            raise HTTPException(409, "Fingerprint does not match the discovered host key")
    audit.record("client_server_host_key_confirmed", who.email, org_id=who.org_id,
                 server_id=str(server_id), fingerprint=body.fingerprint)
    return {"fingerprint": body.fingerprint, "confirmed": True}
