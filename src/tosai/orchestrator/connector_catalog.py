"""Platform-only connector allowlists and organization grants."""
import json
from contextlib import closing
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from jsonschema import Draft202012Validator, SchemaError
from pydantic import BaseModel, Field, field_validator

from tosai.core import audit
from tosai.core.tenancy import connect

from . import connector_http, model_catalog
from .model_admin import platform_admin
from .user_admin import AccountRoute

routes = APIRouter(prefix="/admin", route_class=AccountRoute)


class Tool(BaseModel, extra="forbid"):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    risk: Literal["read", "write"]
    input_schema: dict

    @field_validator("input_schema")
    @classmethod
    def validate_schema(cls, schema):
        def local_keywords(value):
            if isinstance(value, dict):
                return all(not key.startswith("$") and local_keywords(item) for key, item in value.items())
            if isinstance(value, list):
                return all(map(local_keywords, value))
            return True

        if (len(json.dumps(schema)) > 4096 or schema.get("type") != "object"
                or schema.get("additionalProperties") is not False or not local_keywords(schema)):
            raise ValueError("Use a bounded object schema with no references or extra properties.")
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError:
            raise ValueError("Invalid tool input schema.") from None
        return schema


class Connector(BaseModel, extra="forbid"):
    label: str = Field(min_length=1, max_length=80)
    transport: Literal["https"] = "https"
    url: str = Field(min_length=1, max_length=400)
    tools: list[Tool] = Field(min_length=1, max_length=16)


class Grant(BaseModel, extra="forbid"):
    enabled: bool
    secret: str | None = Field(default=None, max_length=512, pattern=r"^[A-Za-z0-9._~+/=-]{8,512}$")


def _has_grant_ciphertext(con):
    return any(row[1] == "ciphertext" for row in con.execute("PRAGMA table_info(connector_grants)"))


def _upgrade_grants(con):
    # Write callers already hold BEGIN IMMEDIATE. Standalone setup must take
    # the same lock and recheck in case another request upgraded while we waited.
    def add_column():
        if not _has_grant_ciphertext(con):
            con.execute("ALTER TABLE connector_grants ADD COLUMN ciphertext BLOB")

    if con.in_transaction:
        add_column()
    else:
        with con:
            con.execute("BEGIN IMMEDIATE")
            add_column()


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS connectors (
        name TEXT PRIMARY KEY, config TEXT NOT NULL, ciphertext BLOB, revision INTEGER NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS connector_grants (
        connector TEXT NOT NULL REFERENCES connectors(name) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), ciphertext BLOB, PRIMARY KEY(connector,org_id)
    )""")
    if not _has_grant_ciphertext(con):
        _upgrade_grants(con)
    con.execute("""CREATE TABLE IF NOT EXISTS connector_daily (
        org_id INTEGER NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
        PRIMARY KEY(org_id,day)
    )""")


def day():
    return datetime.now(UTC).date().isoformat()


@routes.get("/connectors")
def list_connectors(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        grants = {}
        for name, org in con.execute("SELECT connector,org_id FROM connector_grants ORDER BY org_id"):
            grants.setdefault(name, []).append(org)
        return [{"name": name, **json.loads(config),
                 "organizations": grants.get(name, [])} for name, config in con.execute(
            "SELECT name,config FROM connectors ORDER BY name")]


@routes.put("/connectors/{name}")
def save(name: model_catalog.Name, body: Connector, who=Depends(platform_admin)):
    try:
        parsed = connector_http.destination(body.url)
    except ValueError:
        raise HTTPException(422, "Choose an allowlisted HTTPS connector URL.") from None
    if len(name) > 24 or "__" in name or len({tool.name for tool in body.tools}) != len(body.tools):
        raise HTTPException(422, "Use a short connector ID and unique tool names.")
    config = body.model_dump()
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        prior = con.execute("SELECT config FROM connectors WHERE name=?", (name,)).fetchone()
        if prior and json.loads(prior[0])["url"] != body.url:
            con.execute("DELETE FROM connector_grants WHERE connector=?", (name,))
        con.execute("""INSERT INTO connectors VALUES (?,?,?,1)
            ON CONFLICT(name) DO UPDATE SET config=excluded.config, ciphertext=excluded.ciphertext, revision=revision+1
            """, (name, json.dumps(config), None))
        audit.record_in(con, "connector_saved", who.email, org_id=who.org_id, connector=name,
                        host=parsed.hostname, tool_count=len(body.tools))
    return {"name": name}


@routes.put("/connectors/{name}/orgs/{org_id}")
def grant(name: model_catalog.Name, org_id: int, body: Grant, who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        if not con.execute("SELECT 1 FROM connectors WHERE name=?", (name,)).fetchone() or not con.execute(
            "SELECT 1 FROM orgs WHERE id=?", (org_id,)
        ).fetchone():
            raise HTTPException(404, "Connector or organization unavailable.")
        if body.enabled:
            secret = None
            if body.secret is not None:
                try:
                    secret = model_catalog._cipher().encrypt(body.secret.encode())
                except model_catalog.KeyUnavailable:
                    raise HTTPException(503, "Provider master key is unavailable.") from None
            con.execute("""INSERT INTO connector_grants(connector,org_id,ciphertext) VALUES (?,?,?)
                ON CONFLICT(connector,org_id) DO UPDATE SET ciphertext=coalesce(excluded.ciphertext,ciphertext)
                """, (name, org_id, secret))
            con.execute("UPDATE connectors SET revision=revision+1 WHERE name=?", (name,))
        else:
            con.execute("DELETE FROM connector_grants WHERE connector=? AND org_id=?", (name, org_id))
            con.execute("UPDATE connectors SET revision=revision+1 WHERE name=?", (name,))
        audit.record_in(con, "connector_grant_changed", who.email, org_id=org_id,
                        connector=name, enabled=body.enabled)
    return {"enabled": body.enabled}


@routes.get("/connector-usage")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        setup(con)
        return [{"org_id": org, "calls": calls} for org, calls in con.execute(
            "SELECT org_id,calls FROM connector_daily WHERE day=?", (day(),))]
