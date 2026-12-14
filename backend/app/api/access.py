"""Groups of people, and which groups may read a document."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import note
from app.core.auth import refuse, require_admin, require_member, workspace

router = APIRouter(dependencies=[Depends(require_admin)])


class NewGroup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)


class Members(BaseModel):
    user_ids: list[str] = Field(max_length=10_000)


class Access(BaseModel):
    group_ids: list[str] = Field(max_length=1_000)


def company(request: Request) -> str:
    return require_member(request)["workspace_id"]


def own_group(request: Request, group_id: str) -> dict:
    group = request.app.state.platform.group(company(request), group_id)
    if group is None:
        raise HTTPException(404, "No such group")
    return group


@router.get("/groups")
def groups(request: Request):
    return request.app.state.platform.groups(company(request))


@router.post("/groups")
def create_group(body: NewGroup, request: Request):
    try:
        group = request.app.state.platform.create_group(company(request), body.name)
    except ValueError as error:
        refuse(error)
    note(request, f"Created the group {group['name']}")
    return group


@router.delete("/groups/{group_id}")
def delete_group(group_id: str, request: Request):
    group = own_group(request, group_id)
    try:
        request.app.state.platform.delete_group(company(request), group_id)
    except ValueError as error:
        refuse(error)
    note(request, f"Deleted the group {group['name']}")
    return {"deleted": group_id}


@router.put("/groups/{group_id}/members")
def set_members(group_id: str, body: Members, request: Request):
    group = own_group(request, group_id)
    try:
        request.app.state.platform.set_group_members(company(request), group_id, body.user_ids)
    except ValueError as error:
        refuse(error)
    emails = sorted(u["email"] for u in request.app.state.platform.users(company(request)) if u["id"] in body.user_ids)
    note(request, f"Set the members of {group['name']}: {', '.join(emails) or 'nobody'}")
    return {"id": group_id, "members": sorted(set(body.user_ids))}


@router.put("/documents/{source}/access")
def set_access(source: str, body: Access, request: Request):
    """Limit a document to some groups; no groups opens it to everyone."""

    state = workspace(request)
    with state.store_lock:
        exists = any(d.metadata["source"] == source for d in state.store.documents)
    if not exists:
        raise HTTPException(404, f"{source} is not in the knowledge base")
    try:
        request.app.state.platform.set_document_groups(company(request), source, body.group_ids)
    except ValueError as error:
        refuse(error)
    names = sorted(g["name"] for g in request.app.state.platform.groups(company(request)) if g["id"] in body.group_ids)
    note(request, f"Limited {source} to {', '.join(names)}" if names else f"Opened {source} to everyone")
    return {"source": source, "groups": sorted(set(body.group_ids))}
