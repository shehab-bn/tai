"""Platform-only web search configuration."""
from contextlib import closing
import re

from fastapi import APIRouter, Depends, HTTPException, Request

from tosai.core import audit, web_quota
from tosai.core.tenancy import connect

from . import gemini_search, web_search
from .model_admin import platform_admin
from .model_catalog import KeyUnavailable

routes = APIRouter()


@routes.get("/admin/web-search")
def status(who=Depends(platform_admin)):
    return {"configured": web_search.configured()}


@routes.put("/admin/web-search")
async def configure(request: Request, who=Depends(platform_admin)):
    try:
        body = await request.json()
        key = body["api_key"]
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "Invalid web search credential.") from None
    try:
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            web_search.save_key(con, key)
            audit.record_in(con, "web_search_configured", who.email, org_id=who.org_id, provider="brave")
    except KeyUnavailable:
        raise HTTPException(503, "Provider master key is unavailable.") from None
    return {"configured": True}


@routes.get("/admin/web-usage")
def usage(who=Depends(platform_admin)):
    return web_quota.daily_totals()


@routes.get("/admin/web-search/providers")
def search_providers(who=Depends(platform_admin)):
    return gemini_search.status()


@routes.put("/admin/web-search/providers")
async def configure_search_providers(request: Request, who=Depends(platform_admin)):
    try:
        body = await request.json()
        order = body["order"]
        key = body.get("gemini_key")
        if not isinstance(order, str) or order not in gemini_search.ORDERS or (
            key is not None and (not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key))
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "Invalid search provider configuration.") from None
    try:
        with closing(connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            gemini_search.configure(con, order, key=key)
            audit.record_in(con, "web_search_order_configured", who.email, org_id=who.org_id,
                            order=order, gemini_key_changed=key is not None)
    except KeyUnavailable:
        raise HTTPException(503, "Provider master key is unavailable.") from None
    return gemini_search.status()
