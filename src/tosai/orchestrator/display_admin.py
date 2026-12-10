"""Platform administration for display-model names and tiers."""
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException

from tosai.core import audit
from tosai.core.tenancy import connect
from . import display_models, model_catalog
from .model_admin import platform_admin

routes = APIRouter(prefix="/admin/display-models")


@routes.get("")
def list_models(who=Depends(platform_admin)):
    with closing(connect()) as con, con:
        return [{"id": name, **model.model_dump()} for name, model in display_models.models(con)]


@routes.put("/{name}")
def save_model(name: model_catalog.Name, model: display_models.DisplayModel, who=Depends(platform_admin)):
    known_routes = {model_catalog.PREFIX + route["name"] for route in model_catalog.routes()}
    tier_ids = {tier.id for tier in model.tiers}
    if (name == "auto" or len(tier_ids) != len(model.tiers)
            or any(tier.route not in known_routes for tier in model.tiers)
            or (model.fixed_auto_tier and model.fixed_auto_tier not in tier_ids)):
        raise HTTPException(422, "Select unique tiers and existing routes.")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = display_models.models(con)
        if len(previous) >= 100 and name not in dict(previous):
            raise HTTPException(409, "The display model catalog is full.")
        if model.successor and (model.enabled or model.successor == name
                                or not (successor := dict(previous).get(model.successor)) or not successor.enabled):
            raise HTTPException(422, "Choose a different enabled successor for the retired model.")
        if model.latest and any(other.latest and item != name for item, other in previous):
            raise HTTPException(409, "Unset Latest on the existing model first.")
        con.execute("INSERT OR REPLACE INTO display_models VALUES (?, ?)", (name, model.model_dump_json()))
        audit.record_in(con, "display_model_saved", who.email, org_id=who.org_id, model_id=name,
                        enabled=model.enabled, latest=model.latest, tiers=sorted(tier_ids))
    return {"id": name, **model.model_dump()}
