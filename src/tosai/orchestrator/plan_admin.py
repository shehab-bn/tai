"""Platform administration for plans and monthly usage."""
from contextlib import closing
import json
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from tosai.core import audit, plans
from tosai.core.tenancy import STAFF_ORG, connect

from . import model_catalog
from .model_admin import platform_admin

routes = APIRouter(prefix="/admin")


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: model_catalog.Name


@routes.get("/plans")
def list_plans(who=Depends(platform_admin)):
    with closing(connect()) as con:
        plans.setup(con)
        result = []
        for name, config in con.execute("SELECT name, config FROM plans ORDER BY name"):
            plan = plans.Plan.model_validate_json(config)
            result.append({"name": name, **plan.model_dump(mode="json"), "tools": sorted(plan.tools)})
        return result


def _audit_plan(config):
    # The audit redactor treats keys containing "token" as credentials.
    budget_names = {
        "monthly_tokens": "monthly_budget",
        "attachment_memory_tokens": "attachment_memory_budget",
        "research_tokens": "research_budget",
        "brain_prompt_tokens": "brain_prompt_budget",
    }
    return {budget_names.get(key, key): value for key, value in config.items()}


@routes.put("/plans/{name}")
def save_plan(name: model_catalog.Name, body: plans.Plan, who=Depends(platform_admin)):
    profiles = {model_catalog.PREFIX + row["name"] for row in model_catalog.routes()}
    if not set(body.routes) <= profiles:
        raise HTTPException(422, "Choose existing managed model routes.")
    after = body.model_dump(mode="json")
    after["tools"] = sorted(body.tools)
    after["routes"] = list(dict.fromkeys(body.routes))
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plans.setup(con)
        row = con.execute("SELECT config FROM plans WHERE name = ?", (name,)).fetchone()
        con.execute("""INSERT INTO plans VALUES (?, ?)
                       ON CONFLICT(name) DO UPDATE SET config = excluded.config""", (name, json.dumps(after)))
    audit.record("plan_saved", who.email, org_id=who.org_id, name=name,
                 before=_audit_plan(json.loads(row[0])) if row else None, after=_audit_plan(after))
    return {"name": name, **after}


@routes.put("/orgs/{org_id}/plan")
def assign_plan(org_id: int, body: Assignment, who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        plans.setup(con)
        if org_id == STAFF_ORG or not con.execute("SELECT 1 FROM orgs WHERE id = ?", (org_id,)).fetchone():
            raise HTTPException(404, "Client organization unavailable.")
        if not con.execute("SELECT 1 FROM plans WHERE name = ?", (body.plan,)).fetchone():
            raise HTTPException(422, "Plan unavailable.")
        row = con.execute("SELECT name FROM org_plans WHERE org_id = ?", (org_id,)).fetchone()
        con.execute("""INSERT INTO org_plans VALUES (?, ?)
                       ON CONFLICT(org_id) DO UPDATE SET name = excluded.name""", (org_id, body.plan))
    audit.record("org_plan_assigned", who.email, org_id=who.org_id, client_org_id=org_id,
                 before=row[0] if row else None, after=body.plan)
    return {"org_id": org_id, "plan": body.plan}


@routes.get("/usage")
def monthly_usage(who=Depends(platform_admin)):
    with closing(connect()) as con:
        plans.setup(con)
        con.row_factory = sqlite3.Row
        orgs = con.execute("""
            SELECT orgs.id, orgs.name, org_plans.name AS plan,
                   json_extract(plans.config, '$.monthly_tokens') AS budget
            FROM orgs LEFT JOIN org_plans ON orgs.id = org_plans.org_id
            LEFT JOIN plans ON org_plans.name = plans.name ORDER BY orgs.name
        """).fetchall()
        rows = []
        if plans.usage_exists(con):
            rows = con.execute("""
                SELECT org_id, route, date(created, 'unixepoch') AS day,
                       json_extract(value, '$.provider') AS provider,
                       SUM(COALESCE(json_extract(value, '$.input_tokens'),
                                    json_extract(value, '$.estimated_input_tokens'), 0)) AS input_tokens,
                       SUM(COALESCE(json_extract(value, '$.output_tokens'),
                                    json_extract(value, '$.estimated_output_tokens'), 0)) AS output_tokens,
                       SUM(json_extract(value, '$.cost')) AS cost
                FROM ai_usage, json_each(attempts) WHERE created >= ?
                GROUP BY org_id, route, day, provider ORDER BY day DESC, org_id, route, provider
            """, (plans.month_start(time.time()),)).fetchall()
    return {"orgs": list(map(dict, orgs)), "rows": list(map(dict, rows))}
