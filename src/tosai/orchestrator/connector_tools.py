"""Expose only the platform allowlist to an explicitly confined connector transport."""
import asyncio
import json
from contextlib import closing
from uuid import uuid4

from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from jsonschema import Draft202012Validator

from tosai.core import audit, plans
from tosai.core.policy import Risk, role_max_risk
from tosai.core.tenancy import connect

from . import connector_catalog, connector_http, model_catalog, web_tools
from .attachment_content import _reject_secret

PREFIX = "mcp__"
APPROVAL = "connector_write"


def _available(con, org_id):
    plan = plans.assigned(con, org_id)
    if plan and plan.approved_connectors:
        connector_catalog.setup(con)
        return con.execute("""SELECT c.name,c.config,c.revision FROM connectors c JOIN connector_grants g
                              ON g.connector=c.name WHERE g.org_id=? ORDER BY c.name LIMIT 12""", (org_id,)).fetchall()
    return []


def definitions(org_id):
    with closing(connect()) as con, con:
        enabled = _available(con, org_id)
    return [{"type": "function", "function": {
        "name": f"{PREFIX}{name}__{tool['name']}",
        "description": f"Invoke the approved {name} connector operation {tool['name']}.",
        "parameters": {"type": "object", "properties": {"input": tool["input_schema"]},
                       "required": ["input"], "additionalProperties": False},
    }} for name, config, _ in enabled for tool in json.loads(config)["tools"] if "input_schema" in tool]


def _op(con, org, name, tool):
    for alias, config, revision in _available(con, org):
        if alias == name:
            settings = json.loads(config)
            for candidate in settings["tools"]:
                if candidate["name"] == tool and "input_schema" in candidate:
                    return settings["url"], candidate["risk"], revision, candidate["input_schema"]
    return None


def role(con, org, email):
    row = con.execute("SELECT role FROM users WHERE org_id=? AND email=? AND disabled=0", (org, email)).fetchone()
    return role_max_risk(row[0]) if row else None


def reserve(session, alias, operation, expected, approver):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        org = session.org_id
        if _op(con, org, alias, operation) != expected:
            raise PermissionError("Connector is no longer available.")
        if not con.execute("SELECT 1 FROM api_chats WHERE org_id=? AND id=? AND user=?",
                           (org, session.id, session.user)).fetchone():
            raise PermissionError("Connector chat is unavailable.")
        requester = role(con, org, session.user)
        approver_risk = role(con, org, approver) if approver else None
        if requester is None or (expected[1] == "write" and (
            requester < Risk.CHANGE or approver_risk is None or approver_risk < Risk.CHANGE
        )):
            raise PermissionError("Connector approval or account is no longer valid.")
        plan = plans.assigned(con, org)
        if not con.execute("""INSERT INTO connector_daily VALUES (?,?,1)
            ON CONFLICT(org_id,day) DO UPDATE SET calls=calls+1 WHERE calls<?
            """, (org, connector_catalog.day(), plan.connector_calls_per_day)).rowcount:
            raise plans.QuotaExceeded("Daily connector limit reached.")
        secret, = con.execute("SELECT ciphertext FROM connector_grants WHERE connector=? AND org_id=?", (alias, org)).fetchone()
        return model_catalog._cipher().decrypt(secret).decode() if secret else None


class ConnectorTools:
    def __init__(self, transport):
        self.transport = transport

    async def invoke(self, session, name, raw, approve):
        from .agent import ApprovalRequest

        alias = operation = ""
        result = "refused"
        size = 0
        try:
            requested, action = name.removeprefix(PREFIX).split("__", 1)
            if not isinstance(raw, str) or len(raw.encode()) > 8192:
                raise ValueError
            params = json.loads(raw)
            if not isinstance(params, dict) or set(params) != {"input"} or not isinstance(params["input"], dict):
                raise ValueError
            _reject_secret(json.dumps(params, ensure_ascii=False))
            if any(key in params["input"] for key in ("approval", "token", "authorization")):
                raise ValueError
            with closing(connect()) as con, con:
                selected = _op(con, session.org_id, requested, action)
                eligible = role(con, session.org_id, session.user)
            if not selected or eligible is None:
                return "Connector tool is unavailable."
            alias, operation = requested, action
            url, risk, _, schema = selected
            if not Draft202012Validator(schema).is_valid(params["input"]):
                return "Connector input does not match the approved schema."
            connector_http.destination(url)
            approver = None
            if risk == "write":
                if eligible < Risk.CHANGE or role_max_risk(session.role) < Risk.CHANGE:
                    return "Your role cannot request connector changes."
                approved, approver = await approve(ApprovalRequest(
                    uuid4().hex, session.id, APPROVAL, {"connector": alias, "operation": operation, "input": params["input"]},
                    "change", "This approved connector can modify external records.",
                ))
                if not approved or not approver:
                    return "Connector change declined."
            credential = reserve(session, alias, operation, selected, approver)
            async with asyncio.timeout(15):
                output = await self.transport(url, operation, params["input"], credential)
            encoded = json.dumps(output, ensure_ascii=False)
            if credential and credential in encoded:
                return "Connector returned a credential and its response was withheld."
            _reject_secret(encoded)
            size = len(encoded.encode())
            if size > 65536:
                return "Connector response exceeded its size limit."
            result = "ok"
            return web_tools.fenced({"connector": alias, "result": output})
        except (PermissionError, plans.QuotaExceeded) as exc:
            return str(exc)
        except (HTTPException, InvalidToken, model_catalog.KeyUnavailable, ValueError, TypeError, OSError):
            return "Connector request was invalid or unavailable."
        except Exception:
            return "Connector request failed."
        finally:
            audit.record("connector_call", session.user, org_id=session.org_id, session=session.id,
                         connector=alias, operation=operation, bytes=size, result=result)
