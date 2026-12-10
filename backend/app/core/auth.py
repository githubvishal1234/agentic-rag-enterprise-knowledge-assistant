"""Shared-password sign-in with two roles.

ASSISTANT_PASSWORD lets employees ask questions; ASSISTANT_ADMIN_PASSWORD
also lets admins add and remove documents. With neither set, sign-in is off
and everyone acts as admin, which suits local development.
"""

import hmac
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.core.settings import setting

router = APIRouter()


def passwords() -> dict[str, str]:
    """Role -> password from the environment, admin checked first."""

    roles = {
        "admin": setting("ADMIN_PASSWORD"),
        "user": setting("PASSWORD"),
    }
    return {role: password for role, password in roles.items() if password}


def auth_required() -> bool:
    return bool(passwords())


def current_role(request: Request) -> str | None:
    if not auth_required():
        return "admin"

    role = request.session.get("role")
    return role if role in passwords() else None


def require_user(request: Request) -> str:
    role = current_role(request)

    if role is None:
        raise HTTPException(401, "Sign in to continue")

    return role


def require_admin(role: str = Depends(require_user)) -> str:
    if role != "admin":
        raise HTTPException(403, "Only admins can do this")

    return role


class LoginRequest(BaseModel):
    password: str = Field(max_length=1000)


@router.post("/login")
def login(body: LoginRequest, request: Request):
    # Imported here because security builds on this module.
    from app.core.security import LOGIN_FAILURES, LOGIN_WINDOW, client_address, too_many

    limiter = request.app.state.limiter
    key = f"login:{client_address(request)}"
    blocked = "Too many wrong passwords. Try again in {} minutes."

    # A blocked address is refused even with the right password, or guessing
    # could simply go on.
    if auth_required() and (seconds := limiter.wait(key, LOGIN_FAILURES, LOGIN_WINDOW)):
        raise too_many(blocked.format(-(-seconds // 60)), seconds)

    for role, password in passwords().items():
        if hmac.compare_digest(body.password.encode(), password.encode()):
            request.session.clear()
            request.session["role"] = role
            request.session["id"] = secrets.token_hex(8)
            return {"role": role}

    if not auth_required():
        return {"role": "admin"}

    # Counted before the pause, so guesses sent in parallel count too.
    limiter.take(key, LOGIN_FAILURES, LOGIN_WINDOW)
    time.sleep(1)
    raise HTTPException(401, "That password isn't right")


@router.post("/logout")
def logout(request: Request, response: Response):
    from app.core.security import BROWSER_COOKIE

    request.session.clear()
    # The next person on this computer must not inherit the conversations.
    response.delete_cookie(BROWSER_COOKIE, httponly=True, samesite="lax")
    return {"role": None}


@router.get("/me")
def me(request: Request):
    return {"role": current_role(request), "auth_required": auth_required()}
