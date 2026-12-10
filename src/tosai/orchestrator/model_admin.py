"""Platform-only configuration endpoints for the shared model catalog."""
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from pydantic import BaseModel

from tosai.core import audit, plans

from . import model_catalog as catalog, provider_keys, router
from .device_api import chat_auth
from .identity import auth, staff_tools

routes = APIRouter()


class ProviderTest(BaseModel):
    model: catalog.ModelName


def platform_admin(who=Depends(auth)):
    if not who.platform_admin:
        raise HTTPException(403, "Platform admin required")
    return who


@routes.get("/admin/providers")
def providers(who=Depends(platform_admin)):
    return catalog.providers()


@routes.get("/admin/routes")
def model_routes(who=Depends(platform_admin)):
    return catalog.routes()


@routes.get("/model-routes")
def available_routes(who=Depends(chat_auth)):
    plan = plans.current(who.org_id)
    if getattr(plan, "display_models", False):
        from . import display_models

        return display_models.public_choices(who.org_id)
    options = [route for route in catalog.available_routes() if not plan or route["profile"] in plan.routes]
    if staff_tools(who):
        options = [{"profile": name, "label": name,
                    **({"vision": True} if any(step.get("vision") is True and step.get("max_images", 0) > 0
                                               for step in steps) else {})}
                   for name, steps in router.cfg().get("profiles", {}).items()
                   if not plan or name in plan.routes] + options
    elif not plan:
        options.insert(0, {"profile": "default", "label": "Default"})
    return options


async def _save(request: Request, who, name, schema, save, event):
    try:
        body = schema.model_validate(await request.json())
    except ValueError:
        # Validation errors can contain the original input, including credentials.
        raise HTTPException(422, "Invalid model configuration") from None
    try:
        before, after = save(name, body)
    except catalog.KeyUnavailable:
        raise HTTPException(503, "Provider master key is unavailable") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    audit.record(event, who.email, org_id=who.org_id, before=before,
                 after={k: v for k, v in after.items() if k != "key_hint"})
    return after


@routes.put("/admin/providers/{name}")
async def save_provider(name: catalog.Name, request: Request, who=Depends(platform_admin)):
    return await _save(request, who, name, catalog.Provider, catalog.save_provider, "provider_saved")


@routes.put("/admin/routes/{name}")
async def save_route(name: catalog.Name, request: Request, who=Depends(platform_admin)):
    return await _save(request, who, name, catalog.Route, catalog.save_route, "model_route_saved")


async def _probe(who, name, action, entries):
    answered = None
    try:
        answered = await router.probe(entries())
    except (KeyError, ValueError, RuntimeError):
        pass
    audit.record(action, who.email, org_id=who.org_id, name=name, ok=answered is not None)
    if answered is None:
        raise HTTPException(502, "No model answered the test request")
    return {"model": answered}


@routes.post("/admin/providers/{name}/test")
async def test_provider(name: catalog.Name, body: ProviderTest, who=Depends(platform_admin)):
    return await _probe(who, name, "provider_tested", lambda: [catalog.probe_entry(name, body.model)])


@routes.post("/admin/routes/{name}/dry-run")
async def dry_run(name: catalog.Name, who=Depends(platform_admin)):
    return await _probe(who, name, "model_route_tested", lambda: catalog.route_entries(name, tools=False))


@routes.get("/admin/providers/{name}/keys")
def list_provider_keys(name: catalog.Name, who=Depends(platform_admin)):
    with catalog._db() as con:
        return provider_keys.list_keys(con, name)


async def _save_key(name, who, request, key_id=None):
    try:
        body = await request.json()
        if not isinstance(body, dict) or not body.keys() <= {"label", "api_key", "enabled"}:
            raise ValueError
        label, key = body["label"], body.get("api_key")
        enabled = body.get("enabled", True)
        if (not isinstance(label, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._-]{0,47}", label)
                or type(enabled) is not bool or (key is not None and (
                    not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key) or key in label
                ))):
            raise ValueError
        return provider_keys.change(name, who, key_id=key_id, label=label, secret=key, enabled=enabled)
    except KeyError:
        raise HTTPException(404, "Provider or credential unavailable.") from None
    except catalog.KeyUnavailable:
        raise HTTPException(503, "Provider master key is unavailable.") from None
    except ValueError:
        raise HTTPException(422, "Invalid provider credential configuration.") from None


@routes.post("/admin/providers/{name}/keys", status_code=201)
async def add_provider_key(name: catalog.Name, request: Request, who=Depends(platform_admin)):
    return await _save_key(name, who, request)


@routes.put("/admin/providers/{name}/keys/{credential}")
async def edit_provider_key(name: catalog.Name, credential: str, request: Request, who=Depends(platform_admin)):
    return await _save_key(name, who, request, credential)


@routes.delete("/admin/providers/{name}/keys/{credential}")
def remove_provider_key(name: catalog.Name, credential: str, who=Depends(platform_admin)):
    try:
        return provider_keys.change(name, who, key_id=credential, delete=True)
    except KeyError:
        raise HTTPException(404, "Provider or credential unavailable.") from None


@routes.post("/admin/providers/{name}/keys/{credential}/test")
async def test_provider_key(name: catalog.Name, credential: str, body: ProviderTest, who=Depends(platform_admin)):
    return await _probe(who, name, "provider_key_tested", lambda: [catalog.probe_entry(name, body.model, credential)])
