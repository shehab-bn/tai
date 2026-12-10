"""Cloud server registrations. Registering a destination makes no connection."""
from contextlib import closing, contextmanager
from ipaddress import IPv4Address
from sqlite3 import Row
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from tosai.core import audit, plans
from tosai.core.settings import cloud_mode
from tosai.core.tenancy import STAFF_ORG, connect

from tosai.servers.cloud_operations import SERVICE_PATTERN

from .identity import auth

routes = APIRouter(prefix="/client/servers")
FIELDS = "id, name, host, port, username"


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    host: IPv4Address
    port: int = Field(default=22, ge=1, le=65535, strict=True)
    username: str = Field(pattern=r"^[a-z_][a-z0-9_-]{0,31}$")
    authorized: Literal[True]


class RestartServices(BaseModel):
    model_config = ConfigDict(extra="forbid")

    services: list[Annotated[str, Field(pattern=f"^{SERVICE_PATTERN}$")]] = Field(max_length=32)


def setup_servers(con):
    con.execute("""CREATE TABLE IF NOT EXISTS client_servers (
        org_id INTEGER NOT NULL REFERENCES orgs(id),
        id TEXT NOT NULL,
        name TEXT NOT NULL,
        host TEXT NOT NULL,
        port INTEGER NOT NULL,
        username TEXT NOT NULL,
        authorized_by TEXT NOT NULL,
        authorized_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (org_id, id),
        UNIQUE (org_id, host, port, username))""")

    con.execute("""CREATE TABLE IF NOT EXISTS client_restart_services (
        org_id INTEGER NOT NULL,
        server_id TEXT NOT NULL,
        service TEXT NOT NULL,
        PRIMARY KEY (org_id, server_id, service),
        FOREIGN KEY (org_id, server_id) REFERENCES client_servers(org_id, id) ON DELETE CASCADE)""")


@contextmanager
def server_db(who, *, write=False, require_plan=True):
    if not cloud_mode() or who.org_id == STAFF_ORG:
        raise HTTPException(403, "Client servers require a Cloud organization")
    if write and who.role != "admin":
        raise HTTPException(403, "Organization admin required")
    with closing(connect()) as con, con:
        if write:
            con.execute("BEGIN IMMEDIATE")
        plan = plans.assigned(con, who.org_id)
        if require_plan and (not plan or "own-server" not in plan.tools):
            raise HTTPException(403, "Server tools are unavailable on this plan")
        setup_servers(con)
        yield con, plan


@routes.get("")
def listing(who=Depends(auth)):
    with server_db(who) as (con, _):
        con.row_factory = Row
        return [dict(row) for row in con.execute(
            f"SELECT {FIELDS} FROM client_servers WHERE org_id = ? ORDER BY name, id", (who.org_id,))]


@routes.post("", status_code=201)
def add(body: Registration, who=Depends(auth)):
    host = str(body.host)
    if not body.host.is_global or body.host.is_multicast or body.host.is_reserved:
        raise HTTPException(422, "Use a public unicast IPv4 address")
    server = dict(id=str(uuid4()), name=body.name, host=host, port=body.port, username=body.username)
    with server_db(who, write=True) as (con, plan):
        if con.execute("SELECT count(*) FROM client_servers WHERE org_id = ?", (who.org_id,)).fetchone()[0] >= plan.max_servers:
            raise HTTPException(409, "Server limit reached")
        result = con.execute("""INSERT INTO client_servers
            (org_id, id, name, host, port, username, authorized_by)
            VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, host, port, username) DO NOTHING""",
            (who.org_id, server["id"], body.name, host, body.port, body.username, who.email))
        if not result.rowcount:
            raise HTTPException(409, "Server already registered")
    audit.record("client_server_added", who.email, org_id=who.org_id, server=server)
    return server


@routes.delete("/{server_id}")
def remove(server_id: UUID, who=Depends(auth)):
    from tosai.orchestrator.client_credentials import setup_credentials

    with server_db(who, write=True, require_plan=False) as (con, _):
        setup_credentials(con)
        result = con.execute("DELETE FROM client_servers WHERE org_id = ? AND id = ?",
                             (who.org_id, str(server_id)))
        if not result.rowcount:
            raise HTTPException(404, "Server not found")
        con.execute("DELETE FROM client_server_keys WHERE org_id = ?", (who.org_id,))
    audit.record("client_server_removed", who.email, org_id=who.org_id, server_id=str(server_id))
    return {"ok": True}

@routes.get("/{server_id}/restart-services")
def restart_services(server_id: UUID, who=Depends(auth)):
    with server_db(who) as (con, _):
        return {"services": _restart_services(con, who.org_id, server_id)}


def _restart_services(con, org_id, server_id):
    if not con.execute("SELECT 1 FROM client_servers WHERE org_id = ? AND id = ?",
                       (org_id, str(server_id))).fetchone():
        raise HTTPException(404, "Server not found")
    return [row[0] for row in con.execute("""SELECT service FROM client_restart_services
        WHERE org_id = ? AND server_id = ? ORDER BY service""", (org_id, str(server_id)))]


@routes.put("/{server_id}/restart-services")
def set_restart_services(server_id: UUID, body: RestartServices, who=Depends(auth)):
    services = sorted(set(body.services))
    with server_db(who, write=True) as (con, _):
        previous = _restart_services(con, who.org_id, server_id)
        con.execute("DELETE FROM client_restart_services WHERE org_id = ? AND server_id = ?",
                    (who.org_id, str(server_id)))
        con.executemany("INSERT INTO client_restart_services VALUES (?, ?, ?)",
                        [(who.org_id, str(server_id), service) for service in services])
    audit.record("client_restart_services_changed", who.email, org_id=who.org_id,
                 server_id=str(server_id), previous=previous, services=services)
    return {"services": services}
