"""Admin-only account management for the dashboard."""
from collections.abc import Callable
from sqlite3 import IntegrityError

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, SecretStr

from tosai.core import audit, users


class AccountRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def handle_account(request: Request):
            try:
                return await handle(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid account form") from None

        return handle_account


class Account(BaseModel):
    email: str


class PasswordChange(Account):
    password: SecretStr


class NewAccount(PasswordChange):
    name: str
    role: str


class AccountStatus(Account):
    disabled: bool = True


class RoleChange(Account):
    role: str


def _change(action: Callable, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except KeyError:
        raise HTTPException(404, "User not found") from None
    except users.LastActiveAdmin as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "Email already exists") from None


def routes(auth):
    router = APIRouter(prefix="/users", route_class=AccountRoute)

    def admin(who=Depends(auth)):
        if who.role != "admin":
            raise HTTPException(403, "Admin role required")
        return who

    @router.get("")
    def list_accounts(actor=Depends(admin)):
        return users.list_users(actor.org_id)

    @router.post("", status_code=201)
    def add_account(body: NewAccount, actor=Depends(admin)):
        user = _change(users.add_user, body.email, body.name, body.role, body.password.get_secret_value(), org_id=actor.org_id)
        audit.record("user_add", actor.email, org_id=actor.org_id, email=user.email, role=user.role)
        return {"ok": True}

    @router.post("/role")
    def change_role(body: RoleChange, actor=Depends(admin)):
        email = body.email.strip().lower()
        if email == actor.email.lower() and body.role in users.ROLES and body.role != "admin":
            raise HTTPException(403, "You cannot demote your own account")
        _change(users.set_role, email, body.role, org_id=actor.org_id, allow_platform=actor.platform_admin)
        audit.record("user_role", actor.email, org_id=actor.org_id, email=email, role=body.role)
        return {"ok": True}

    @router.post("/disable")
    def update_account_status(body: AccountStatus, actor=Depends(admin)):
        email = body.email.strip().lower()
        if body.disabled and email == actor.email.lower():
            raise HTTPException(403, "You cannot disable your own account")
        _change(users.set_disabled, email, body.disabled, org_id=actor.org_id, allow_platform=actor.platform_admin)
        audit.record("user_disable" if body.disabled else "user_enable", actor.email, org_id=actor.org_id, email=email)
        return {"ok": True}

    @router.post("/password")
    def reset_password(body: PasswordChange, actor=Depends(admin)):
        email = body.email.strip().lower()
        _change(users.set_password, email, body.password.get_secret_value(), org_id=actor.org_id, allow_platform=actor.platform_admin)
        audit.record("user_passwd", actor.email, org_id=actor.org_id, email=email)
        return {"ok": True}

    return router
