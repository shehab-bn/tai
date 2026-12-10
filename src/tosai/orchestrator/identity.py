"""API authentication and authenticated organization identity."""
import asyncio
import os
import secrets
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from tosai.core import audit, plans, tenancy, users
from tosai.core.policy import role_max_risk
from tosai.core.settings import cloud_git_import_enabled, cloud_mode, load_dotenv
from tosai.core.tenancy import STAFF_ORG

from .user_admin import AccountRoute

routes = APIRouter(route_class=AccountRoute)

load_dotenv()


def tokens() -> dict[str, tuple[str, str]]:
    out = {}
    if cloud_mode() or os.getenv("TOSAI_REQUIRE_PRIVILEGED_MFA") == "1":
        return out
    for item in filter(None, os.environ.get("TOSAI_API_TOKENS", "").split(",")):
        tok, user, role = item.strip().split(":")
        out[tok] = (user, role)
    return out


COOKIE = "tosai_sid"
SECURE_COOKIE = os.environ.get("TOSAI_SECURE_COOKIE", "0") == "1"  # set 1 behind HTTPS


def auth(request: Request, authorization: str = Header("")) -> users.User:
    tok = authorization.removeprefix("Bearer ").strip()
    if tok:
        for known, (email, role) in tokens().items():
            if secrets.compare_digest(tok, known):
                return users.User(0, email, email, role)
        raise HTTPException(401, "bad token")
    allowed_write = request.method in ("GET", "HEAD") or request.headers.get("x-tosai") == "1"
    background = request.method == "GET" and (
        request.url.path == "/approvals" or request.url.path.endswith("/stream")
    )
    touch = allowed_write and not background
    u = users.session_user(request.cookies.get(COOKIE), touch=touch)
    if not u:
        raise HTTPException(401, "not signed in")
    if not allowed_write:
        raise HTTPException(403, "missing X-TosAI header")
    return u


# Per-IP login throttle on top of the per-account lockout in core.users.
_attempts: dict[str, deque] = defaultdict(deque)
IP_WINDOW, IP_MAX = 600, 20


def _throttle(ip: str) -> None:
    q, now = _attempts[ip], time.time()
    while q and q[0] < now - IP_WINDOW:
        q.popleft()
    if len(q) >= IP_MAX:
        raise HTTPException(429, "Too many sign-in attempts. Wait a few minutes.")
    q.append(now)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)
    otp: str | None = Field(default=None, max_length=22)


async def authenticate_password(body: Login, request: Request, *, device: bool = False):
    ip = request.client.host if request.client else "?"
    _throttle(ip)
    try:
        sid, u = await asyncio.to_thread(users.login, body.email, body.password, device=device, otp=body.otp)
    except users.LoginError as e:
        # An unauthenticated request cannot append to a customer audit chain.
        audit.record("login_failed", "unauthenticated", ip=ip)
        raise HTTPException(401, str(e))
    audit.record("device_login" if device else "login", u.email, ip=ip, org_id=u.org_id)
    return sid, u


@routes.post("/auth/login")
async def login(body: Login, request: Request, response: Response):
    sid, u = await authenticate_password(body, request)
    response.set_cookie(COOKIE, sid, httponly=True, samesite="strict", secure=SECURE_COOKIE,
                        max_age=users.SESSION_TTL, path="/")
    return identity(u)


@routes.post("/auth/logout")
async def logout(request: Request, response: Response):
    if request.headers.get("x-tosai") != "1":
        raise HTTPException(403, "missing X-TosAI header")
    sid = request.cookies.get(COOKIE)
    if sid and not users.is_device_token(sid):
        users.logout(sid)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


def identity(who: users.User) -> dict:
    plan = plans.current(who.org_id)
    result = {
        "user": who.email, "name": who.name, "role": who.role, "org_id": who.org_id,
        "platform_admin": who.platform_admin, "staff_tools": staff_tools(who),
        "max_risk": role_max_risk(who.role).name.lower(),
        "attachment_limits": {
            field: getattr(plan or plans.DEFAULT_ATTACHMENT_LIMITS, field)
            for field in ("attachment_file_bytes", "attachment_text_bytes", "attachment_files_per_message")
        },
    }
    if cloud_mode() and who.org_id != STAFF_ORG:
        result["repo_credentials"] = True
        if plan and "own-server" in plan.tools:
            result["client_servers"] = True
    if plan and plan.deep_research:
        result["deep_research"] = True
    if plan and plan.image_generation:
        result["image_generation"] = True
    if plan and plan.text_to_speech:
        result["text_to_speech"] = True
    if plan and plan.speech_to_text:
        result["speech_to_text"] = True
    if plan and plan.chat_sharing:
        result["chat_sharing"] = True
    if getattr(plan, "pwa_install", False):
        result["pwa_install"] = True
    if getattr(plan, "support_reports", False):
        result["support_reports"] = True
    if getattr(plan, "prompt_library", False):
        result["prompt_library"] = True
    if getattr(plan, "chat_library", False):
        result["chat_library"] = True
    if getattr(plan, "live_turn_progress", False):
        result["live_turn_progress"] = True
    if plan and plan.artifacts:
        result["artifacts"] = True
    if plan and "coding" in plan.tools:
        result["coding"] = True
        if cloud_mode() and who.org_id != STAFF_ORG and cloud_git_import_enabled():
            result["repo_import"] = True
    return result


def staff_tools(who: users.User) -> bool:
    return who.org_id == STAFF_ORG and not cloud_mode()


@routes.get("/me")
def me(who=Depends(auth)):
    return identity(who)


@routes.get("/admin/orgs")
def organizations(who=Depends(auth)):
    if not who.platform_admin:
        raise HTTPException(403, "Platform admin required")
    return tenancy.list_orgs()
