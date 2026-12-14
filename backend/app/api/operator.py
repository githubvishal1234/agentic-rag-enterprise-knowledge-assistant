"""For whoever runs the service: every company, its usage, plan and status.

Operators are the people whose email is in ASSISTANT_OPERATOR_EMAILS.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import record
from app.core.auth import is_operator, require_member
from app.core.security import month_start
from app.services.activity import ActivityLog
from app.services.platform import PLAN_FIELDS

router = APIRouter(prefix="/operator")

Limit = Field(default=None, ge=1, le=10_000_000)


def require_operator(request: Request) -> dict:
    user = require_member(request)
    if not is_operator(user):
        raise HTTPException(403, "Only the service operator can do this")
    return user


def usage(request: Request, workspace_id: str) -> dict:
    """Read from the company's files and log without loading its index."""

    folder = request.app.state.workspaces.folder(workspace_id)
    documents = folder / "documents"
    log = folder / "app.sqlite"
    return {
        "documents": sum(1 for path in documents.iterdir() if path.is_file()) if documents.exists() else 0,
        **(ActivityLog(log).usage_since(month_start()) if log.exists()
           else {"questions": 0, "tokens": 0, "last_question": None}),
    }


@router.get("/workspaces", dependencies=[Depends(require_operator)])
def workspaces(request: Request):
    return [
        {**company, "usage": usage(request, company["id"])}
        for company in request.app.state.platform.workspaces()
    ]


class Plan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    status: str | None = Field(default=None, pattern="^(active|suspended)$")
    plan: str | None = Field(default=None, max_length=80)
    max_users: int | None = Limit
    max_documents: int | None = Limit
    max_questions_month: int | None = Limit


class Confirm(BaseModel):
    company: str


@router.delete("/workspaces/{workspace_id}")
def delete_company(workspace_id: str, body: Confirm, request: Request, me: dict = Depends(require_operator)):
    """Delete a company and everything it stored, e.g. when its contract
    ends. Can't be undone; the company's name must be typed to confirm."""

    from app.api.company import erase

    company = request.app.state.platform.workspace(workspace_id)
    if company is None:
        raise HTTPException(404, "No such company")
    if workspace_id == me["workspace_id"]:
        raise HTTPException(400, "You can't delete your own company")
    if body.company.strip() != company["name"]:
        raise HTTPException(400, "Type the company's name exactly to confirm")
    erase(request, workspace_id)
    return {"deleted": workspace_id}


@router.patch("/workspaces/{workspace_id}")
def change_plan(workspace_id: str, body: Plan, request: Request, me: dict = Depends(require_operator)):
    """Only the fields sent change; a limit sent as null removes it."""

    platform = request.app.state.platform
    if platform.workspace(workspace_id) is None:
        raise HTTPException(404, "No such company")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("status") == "suspended" and workspace_id == me["workspace_id"]:
        raise HTTPException(400, "You can't suspend your own company")
    if "status" in changes and changes["status"] is None:
        raise HTTPException(400, "Status is active or suspended")
    platform.set_plan(workspace_id, **{key: value for key, value in changes.items() if key in PLAN_FIELDS})
    described = ", ".join(f"{key.replace('_', ' ')} {'none' if value is None else value}" for key, value in changes.items())
    record(request, workspace_id, f"{me['email']} (service provider)", f"Changed the plan: {described}")
    return {**platform.workspace(workspace_id), "usage": usage(request, workspace_id)}
