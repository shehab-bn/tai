"""Cloud device credentials scoped to chat, with no approval privileges."""
import os

from fastapi import APIRouter, Header, HTTPException, Request, Response

from tosai.core import audit, users
from tosai.core.settings import cloud_mode
from tosai.core.tenancy import STAFF_ORG

from . import identity
from .user_admin import AccountRoute

routes = APIRouter(prefix="/auth/device", route_class=AccountRoute)


def _require_cloud_https(request: Request) -> None:
    if not cloud_mode():
        raise HTTPException(404, "Device sign-in is unavailable")
    if request.url.scheme != "https":
        raise HTTPException(403, "Device access requires HTTPS")


def _check_version(request: Request) -> None:
    platform = request.headers.get("x-tosai-platform")
    version = request.headers.get("x-tosai-app-build", "")
    if platform not in ("mac", "android") or not (
        1 <= len(version) <= 9 and version.isascii() and version.isdecimal()
    ):
        raise HTTPException(400, "Invalid app platform or build number")
    minimum = int(os.environ.get(f"TOSAI_MIN_{platform.upper()}_BUILD", "1"))
    if int(version) < max(1, minimum):
        raise HTTPException(426, "Update TosAI to continue")


def _device_user(request: Request, token: str, *, check_version: bool = True) -> users.User:
    _require_cloud_https(request)
    if request.method not in ("GET", "HEAD") and request.headers.get("x-tosai") != "1":
        raise HTTPException(403, "missing X-TosAI header")
    if check_version:
        _check_version(request)
    who = users.session_user(token, device=True, touch=not request.url.path.endswith("/stream"))
    if who is None or who.org_id == STAFF_ORG or who.platform_admin:
        raise HTTPException(401, "bad device token")
    return who


def chat_auth(request: Request, authorization: str = Header("")) -> users.User:
    token = authorization.removeprefix("Bearer ")
    if token != authorization and users.is_device_token(token):
        return _device_user(request, token)
    return identity.auth(request, authorization)


def recheck_attachment_device(con, request: Request, expected: users.User) -> None:
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not users.is_device_token(token):
        return
    who = users.session_user_in(con, token, device=True)
    if (who is None or who.platform_admin or who.org_id == STAFF_ORG
            or (who.id, who.org_id, who.email) != (expected.id, expected.org_id, expected.email)):
        raise HTTPException(401, "bad device token")


@routes.get("/attachment-limits")
def attachment_limits(request: Request, authorization: str = Header("")):
    token = authorization.removeprefix("Bearer ")
    if token == authorization:
        raise HTTPException(401, "bad device token")
    who = _device_user(request, token)
    return identity.identity(who)["attachment_limits"]


@routes.post("/login")
async def login(body: identity.Login, request: Request, response: Response):
    _require_cloud_https(request)
    if request.headers.get("x-tosai") != "1":
        raise HTTPException(403, "missing X-TosAI header")
    _check_version(request)
    token, _ = await identity.authenticate_password(body, request, device=True)
    response.headers["Cache-Control"] = "no-store"
    return {"token": token, "expires_in": users.SESSION_TTL}


@routes.post("/logout")
def logout(request: Request, authorization: str = Header("")):
    token = authorization.removeprefix("Bearer ")
    if token == authorization:
        raise HTTPException(401, "bad device token")
    who = _device_user(request, token, check_version=False)
    users.logout(token)
    audit.record("device_logout", who.email, org_id=who.org_id)
    return {"ok": True}
