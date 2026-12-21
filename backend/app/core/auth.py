"""People sign in with their own email and password, as members of one company.

Roles: an owner runs the company's account, admins also manage documents and
people, members ask questions. The person is looked up again on every
request, so removing someone or changing their role applies at once.

Sign-up creates a new company. It's open while the server has no companies
(first-run setup) and afterwards only if ASSISTANT_SIGNUP=open.
"""

import logging
import secrets
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import note, record
from app.core.settings import setting
from app.services import mailer
from app.services.platform import ADMIN_ROLES, PLAN_FIELDS, Conflict, OverLimit
from app.services.workspace import import_single_company_data

logger = logging.getLogger(__name__)
router = APIRouter()


# --- Who is asking -----------------------------------------------------------


def current_user(request: Request) -> dict | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = request.app.state.platform.user(user_id)
    # Gone, moved to another company, or the password changed since signing in.
    if (
        user is None
        or user["workspace_id"] != request.session.get("workspace_id")
        or user["session_version"] != request.session.get("v", 0)
    ):
        return None
    return user


def require_member(request: Request) -> dict:
    user = current_user(request)
    if user is None:
        raise HTTPException(401, "Sign in to continue")
    if request.app.state.platform.workspace(user["workspace_id"])["status"] == "suspended":
        raise HTTPException(403, "Your company's account is suspended. Contact the service provider.")
    return user


def is_operator(user: dict | None) -> bool:
    """Runs the service: sees every company and sets their plans."""

    emails = {e.strip().lower() for e in (setting("OPERATOR_EMAILS") or "").split(",") if e.strip()}
    return bool(user) and user["email"].lower() in emails


def new_company_limits() -> dict:
    """Limits for companies that sign up themselves, from the environment."""

    limits = {}
    for field in ("max_users", "max_documents", "max_questions_month"):
        value = setting(f"DEFAULT_{field.upper()}")
        if value:
            if not value.isdigit() or int(value) < 1:
                raise ValueError(f"ASSISTANT_DEFAULT_{field.upper()} must be a whole number above 0")
            limits[field] = int(value)
    return limits


def require_user(request: Request) -> str:
    """The signed-in person's role, or 401."""

    return require_member(request)["role"]


def is_admin(role: str | None) -> bool:
    return role in ADMIN_ROLES


def require_admin(role: str = Depends(require_user)) -> str:
    if not is_admin(role):
        raise HTTPException(403, "Only admins can do this")
    return role


def workspace(request: Request):
    """The signed-in person's company workspace. Every route that reads or
    changes documents, tables or conversations goes through this."""

    return request.app.state.workspaces.get(require_member(request)["workspace_id"])


def hidden_sources(request: Request) -> frozenset[str]:
    """Documents the signed-in person may not read: those limited to groups
    they aren't in. Admins and owners read everything."""

    user = require_member(request)
    if is_admin(user["role"]):
        return frozenset()
    return request.app.state.platform.hidden_sources(user["workspace_id"], user["id"])


def signup_open(request: Request) -> bool:
    return setting("SIGNUP") == "open" or not request.app.state.platform.has_workspaces()


# --- Signing in and out -----------------------------------------------------


Text = Annotated[str, Field(min_length=1, max_length=200)]
Password = Annotated[str, Field(min_length=1, max_length=200)]


class Signup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company: Text
    name: Text
    email: Text
    password: Password


class Login(BaseModel):
    email: Text
    password: Password


class Accept(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Text
    email: Text
    password: Password


def start_session(request: Request, user: dict) -> dict:
    request.session.clear()
    request.session.update(
        user_id=user["id"], workspace_id=user["workspace_id"], v=user["session_version"], id=secrets.token_hex(8),
    )
    return me(request)


def refuse(error: ValueError):
    code = 409 if isinstance(error, Conflict) else 400
    raise HTTPException(code, str(error))


@router.post("/signup")
def signup(body: Signup, request: Request):
    """A new company account, with this person as its owner."""

    platform = request.app.state.platform
    if not signup_open(request):
        raise HTTPException(403, "New accounts are by invitation. Ask your company's admin for one.")

    first = not platform.has_workspaces()
    try:
        # The first company is the operator's own and has no limits.
        limits = {} if first else new_company_limits()
        user = platform.create_workspace(body.company, body.name, body.email, body.password, limits)
    except ValueError as error:
        refuse(error)

    if first:
        # A single-company install becomes the first company's workspace.
        copied = import_single_company_data(
            request.app.state.data_dir, request.app.state.workspaces.folder(user["workspace_id"])
        )
        if copied:
            logger.info("Imported existing data into the first workspace: %s", copied)
    record(request, user["workspace_id"], user["email"], f"Created the company account {body.company}")
    return start_session(request, user)


@router.post("/login")
def login(body: Login, request: Request):
    # Imported here because security builds on this module.
    from app.core.security import LOGIN_FAILURES, LOGIN_WINDOW, client_address, too_many

    limiter = request.app.state.limiter
    keys = [f"login:{client_address(request)}", f"login-email:{body.email.strip().lower()}"]
    blocked = "Too many failed sign-ins. Try again in {} minutes."

    # A blocked address or account is refused even with the right password,
    # or guessing could simply go on.
    for key in keys:
        if seconds := limiter.wait(key, LOGIN_FAILURES, LOGIN_WINDOW):
            raise too_many(blocked.format(-(-seconds // 60)), seconds)

    user = request.app.state.platform.authenticate(body.email, body.password)
    if user is None:
        # Counted before the pause, so guesses sent in parallel count too.
        for key in keys:
            limiter.take(key, LOGIN_FAILURES, LOGIN_WINDOW)
        time.sleep(1)
        raise HTTPException(401, "That email or password isn't right")

    record(request, user["workspace_id"], user["email"], "Signed in")
    return start_session(request, user)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"user": None}


@router.get("/me")
def me(request: Request):
    from app.api.branding import branding, product_name

    user = current_user(request)
    if user is None:
        return {
            "user": None, "workspace": None, "signup_open": signup_open(request), "product": product_name(),
            "email_enabled": mailer.enabled(),
        }
    brand = branding(request, user["workspace_id"])
    plan = request.app.state.platform.workspace(user["workspace_id"])
    return {
        "user": {key: user[key] for key in ("id", "name", "email", "role")},
        "workspace": {
            "id": user["workspace_id"], "name": brand["company"], **brand,
            **{field: plan[field] for field in PLAN_FIELDS},
        },
        "operator": is_operator(user),
        "email_enabled": mailer.enabled(),
        "signup_open": signup_open(request),
        "product": product_name(),
    }


class PasswordChange(BaseModel):
    current: Password
    new: Password


@router.post("/account/password")
def change_password(body: PasswordChange, request: Request):
    user = require_member(request)
    try:
        request.app.state.platform.change_password(user["id"], body.current, body.new)
    except ValueError as error:
        refuse(error)
    # Every other session ends; this one carries on.
    start_session(request, request.app.state.platform.user(user["id"]))
    note(request, "Changed their password")
    return {"changed": True}


# --- Password resets ---------------------------------------------------------


class NewPassword(BaseModel):
    password: Password


@router.post("/team/users/{user_id}/reset")
def create_reset(user_id: str, request: Request, role: str = Depends(require_admin)):
    """A link for someone who forgot their password. Valid for a day, once."""

    other = colleague(request, user_id)
    if other["id"] == require_member(request)["id"]:
        raise HTTPException(400, "Change your own password in Settings")
    if other["role"] == "owner" and role != "owner":
        raise HTTPException(403, "Only an owner can do this")
    token = request.app.state.platform.create_reset(other["id"])
    note(request, f"Created a password reset link for {other['email']}")
    emailed = email_reset(request, other, token)
    return {"path": f"/#/reset/{token}", "hours": 24, "emailed": emailed}


def email_reset(request: Request, user: dict, token: str) -> bool:
    from app.api.branding import product_name

    return mailer.send(user["email"], f"Set a new password for {product_name()}", (
        f"Hello {user['name']},\n\n"
        f"Open this link within 24 hours to set a new password for {product_name()}:\n\n"
        f"{mailer.public_url()}/#/reset/{token}\n\n"
        "The link works once. If you didn't ask for this, you can ignore this email.\n"
    ))


class Forgot(BaseModel):
    email: Text


@router.post("/forgot")
def forgot_password(body: Forgot, request: Request):
    """Email a reset link to whoever has this address. The reply is the same
    whether or not they do, so it can't be used to find out who has an
    account."""

    from app.core.security import client_address, too_many

    if not mailer.enabled():
        raise HTTPException(404, "Ask your company's admin for a password reset link")
    limiter = request.app.state.limiter
    for key in (f"forgot:{client_address(request)}", f"forgot-email:{body.email.strip().lower()}"):
        if seconds := limiter.take(key, 5, 15 * 60):
            raise too_many("Too many requests. Try again later.", seconds)

    row = request.app.state.platform._one("SELECT id FROM users WHERE email = ?", body.email.strip().lower())
    if row:
        user = request.app.state.platform.user(row["id"])
        if email_reset(request, user, request.app.state.platform.create_reset(user["id"])):
            record(request, user["workspace_id"], user["email"], "Asked for a password reset email")
    return {"message": "If that email has an account, a link to set a new password is on its way."}


@router.get("/reset/{token}")
def reset_details(token: str, request: Request):
    reset = request.app.state.platform.open_reset(token)
    if reset is None:
        raise HTTPException(404, "This link has expired or been used. Ask your admin for a new one.")
    return {"name": reset["name"]}


@router.post("/reset/{token}")
def use_reset(token: str, body: NewPassword, request: Request):
    try:
        user = request.app.state.platform.use_reset(token, body.password)
    except LookupError as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        refuse(error)
    record(request, user["workspace_id"], user["email"], "Set a new password with a reset link")
    return start_session(request, user)


# --- Invitations -------------------------------------------------------------


class NewInvite(BaseModel):
    role: Literal["admin", "member"] = "member"
    # If given (and email is set up), the link is emailed there too.
    email: str | None = Field(default=None, max_length=254)


@router.post("/team/invites")
def create_invite(body: NewInvite, request: Request, role: str = Depends(require_admin)):
    """A link to send to the new person. The token is shown only now."""

    user = require_member(request)
    try:
        request.app.state.platform.check_room_for_people(user["workspace_id"])
    except OverLimit as error:
        raise HTTPException(403, str(error))
    invite, token = request.app.state.platform.invite(user["workspace_id"], body.role, user["id"])
    note(request, f"Created an invitation to join as {'an admin' if body.role == 'admin' else 'a member'}")
    emailed = False
    if body.email and body.email.strip():
        from app.api.branding import product_name
        from app.services.platform import clean_email

        try:
            to = clean_email(body.email)
        except ValueError as error:
            refuse(error)
        company = request.app.state.platform.workspace(user["workspace_id"])["name"]
        emailed = mailer.send(to, f"{user['name']} invited you to {company} on {product_name()}", (
            f"Hello,\n\n{user['name']} invited you to join {company} on {product_name()}, "
            f"to ask questions of the company's documents.\n\n"
            f"Open this link within 7 days to create your account:\n\n"
            f"{mailer.public_url()}/#/invite/{token}\n\nThe link works once.\n"
        ))
    return {**invite, "token": token, "path": f"/#/invite/{token}", "emailed": emailed}


@router.delete("/team/invites/{invite_id}", dependencies=[Depends(require_admin)])
def revoke_invite(invite_id: str, request: Request):
    if not request.app.state.platform.revoke_invite(require_member(request)["workspace_id"], invite_id):
        raise HTTPException(404, "No such invitation")
    note(request, "Withdrew an invitation")
    return {"revoked": invite_id}


@router.get("/invites/{token}")
def invite_details(token: str, request: Request):
    """What the person opening an invitation link is joining."""

    invite = request.app.state.platform.open_invite(token)
    if invite is None:
        raise HTTPException(404, "This invitation has expired or been used. Ask for a new one.")
    return {"workspace": invite["workspace"], "role": invite["role"]}


@router.post("/invites/{token}/accept")
def accept_invite(token: str, body: Accept, request: Request):
    try:
        user = request.app.state.platform.accept_invite(token, body.name, body.email, body.password)
    except LookupError as error:
        raise HTTPException(404, str(error))
    except OverLimit as error:
        raise HTTPException(403, str(error))
    except ValueError as error:
        refuse(error)
    record(request, user["workspace_id"], user["email"], f"Joined as {'an admin' if user['role'] == 'admin' else 'a member'}")
    return start_session(request, user)


# --- People in the company ---------------------------------------------------


@router.get("/team", dependencies=[Depends(require_admin)])
def team(request: Request):
    platform = request.app.state.platform
    workspace_id = require_member(request)["workspace_id"]
    return {"users": platform.users(workspace_id), "invites": platform.invites(workspace_id)}


class RoleChange(BaseModel):
    role: Literal["owner", "admin", "member"]


def colleague(request: Request, user_id: str) -> dict:
    """Someone in the signed-in person's company, or 404."""

    other = request.app.state.platform.user(user_id)
    if other is None or other["workspace_id"] != require_member(request)["workspace_id"]:
        raise HTTPException(404, "No such person")
    return other


def keep_an_owner(request: Request, other: dict) -> None:
    if other["role"] == "owner" and request.app.state.platform.owners(other["workspace_id"]) == 1:
        raise HTTPException(400, "A company needs an owner. Make someone else the owner first.")


@router.patch("/team/users/{user_id}")
def change_role(user_id: str, body: RoleChange, request: Request, role: str = Depends(require_admin)):
    other = colleague(request, user_id)
    # Only owners can make owners or change an owner.
    if "owner" in (body.role, other["role"]) and role != "owner":
        raise HTTPException(403, "Only an owner can do this")
    if body.role != "owner":
        keep_an_owner(request, other)
    request.app.state.platform.set_role(user_id, body.role)
    if body.role != other["role"]:
        note(request, f"Changed {other['email']} from {other['role']} to {body.role}")
    return colleague(request, user_id)


@router.delete("/team/users/{user_id}")
def remove_user(user_id: str, request: Request, role: str = Depends(require_admin)):
    other = colleague(request, user_id)
    if other["role"] == "owner" and role != "owner":
        raise HTTPException(403, "Only an owner can do this")
    keep_an_owner(request, other)
    request.app.state.platform.remove_user(user_id)
    note(request, f"Removed {other['email']}")
    return {"removed": user_id}
