"""Curated plugin metadata referencing separately approved skills and connectors."""
from contextlib import closing
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from tosai.core import audit, plans
from tosai.core.tenancy import connect
from . import connector_catalog, skill_catalog
from .identity import auth
from .model_admin import platform_admin
from .user_admin import AccountRoute

routes = APIRouter(route_class=AccountRoute)


class Bundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=256)
    skills: list[skill_catalog.Selection] = Field(default_factory=list, max_length=12)
    connectors: list[str] = Field(default_factory=list, max_length=12)


def setup(con):
    con.execute("""CREATE TABLE IF NOT EXISTS plugin_bundles (
        id TEXT PRIMARY KEY, config TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS plugin_grants (
        plugin TEXT NOT NULL REFERENCES plugin_bundles(id) ON DELETE CASCADE,
        org_id INTEGER NOT NULL REFERENCES orgs(id), PRIMARY KEY(plugin,org_id))""")


@routes.post("/admin/plugins", status_code=201)
def publish(body: Bundle, who=Depends(platform_admin)):
    from .attachment_content import _reject_secret
    from .model_catalog import Name
    from pydantic import TypeAdapter, ValidationError

    _reject_secret(body.label)
    _reject_secret(body.description)
    try:
        identifiers = TypeAdapter(list[Name]).validate_python(body.connectors)
    except ValidationError:
        raise HTTPException(422, "Use reviewed connector IDs.") from None
    if not body.skills and not identifiers:
        raise HTTPException(422, "Select at least one skill or connector reference.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        connector_catalog.setup(con)
        if any(not con.execute("SELECT 1 FROM connectors WHERE name=?", (name,)).fetchone()
               for name in identifiers):
            raise HTTPException(422, "Select reviewed connectors.")
        bundle = uuid4().hex
        con.execute("INSERT INTO plugin_bundles VALUES (?, ?)", (bundle, body.model_dump_json()))
        audit.record_in(con, "plugin_catalog_published", who.email, org_id=who.org_id, bundle=bundle)
    return {"id": bundle}


@routes.get("/settings/plugins")
def directory(who=Depends(auth)):
    with closing(connect()) as con:
        setup(con)
        enabled = getattr(plans.assigned(con, who.org_id), "plugin_bundles", False)
        rows = con.execute("""
            SELECT b.id,b.config,g.org_id IS NOT NULL FROM plugin_bundles b
            LEFT JOIN plugin_grants g ON g.plugin=b.id AND g.org_id=?
            WHERE ? OR g.org_id IS NOT NULL ORDER BY b.id LIMIT 100
        """, (who.org_id, enabled))
        output = []
        for bundle, raw, active in rows:
            config = Bundle.model_validate_json(raw)
            output.append({"id": bundle, "label": config.label, "description": config.description,
                           "enabled": bool(active)})
        return output


@routes.put("/settings/plugins/{plugin}")
def configure(plugin: str, body: dict[str, bool], who=Depends(auth)):
    if not who.id or who.role != "admin":
        raise HTTPException(403, "Organization admin access is required.")
    if set(body) != {"enabled"}:
        raise HTTPException(422, "Set plugin enablement explicitly.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        setup(con)
        selected = con.execute("SELECT config FROM plugin_bundles WHERE id=?", (plugin,)).fetchone()
        if selected is None:
            raise HTTPException(404, "Plugin unavailable.")
        if body["enabled"]:
            plan = plans.assigned(con, who.org_id)
            if not getattr(plan, "plugin_bundles", False):
                raise HTTPException(403, "Plugins are disabled on your plan.")
            bundle = Bundle.model_validate_json(selected[0])
            skill_catalog.setup(con)
            connector_catalog.setup(con)
            if bundle.skills and not getattr(plan, "skills", False):
                raise HTTPException(403, "This plan does not include skills.")
            if bundle.connectors and not getattr(plan, "approved_connectors", False):
                raise HTTPException(403, "This plan does not include connectors.")
            if any(not con.execute("""SELECT 1 FROM org_skills WHERE org_id=? AND name=? AND digest=? AND approved=1""",
                                   (who.org_id, skill.name, skill.digest)).fetchone() for skill in bundle.skills):
                raise HTTPException(403, "Approve all pinned skill versions in this organization first.")
            if any(not con.execute("SELECT 1 FROM connector_grants WHERE org_id=? AND connector=?",
                                   (who.org_id, name)).fetchone() for name in bundle.connectors):
                raise HTTPException(403, "Enable the reviewed connectors for this organization first.")
            count = con.execute("SELECT count(*) FROM plugin_grants WHERE org_id=? AND plugin!=?",
                                (who.org_id, plugin)).fetchone()[0]
            if count >= plan.plugins_limit:
                raise HTTPException(429, "Organization plugin limit reached.")
            con.execute("INSERT OR IGNORE INTO plugin_grants VALUES (?, ?)", (plugin, who.org_id))
        else:
            con.execute("DELETE FROM plugin_grants WHERE plugin=? AND org_id=?", (plugin, who.org_id))
        audit.record_in(con, "plugin_enablement_set", who.email, org_id=who.org_id, plugin=plugin,
                        enabled=body["enabled"])
    return {"enabled": body["enabled"]}


@routes.get("/admin/plugins")
def usage(who=Depends(platform_admin)):
    with closing(connect()) as con:
        setup(con)
        rows = con.execute("""SELECT b.id,b.config,count(g.org_id) FROM plugin_bundles b
                            LEFT JOIN plugin_grants g ON g.plugin=b.id GROUP BY b.id ORDER BY b.id LIMIT 100""")
        return [{"id": identifier, "label": Bundle.model_validate_json(raw).label, "enabled_orgs": total}
                for identifier, raw, total in rows]
