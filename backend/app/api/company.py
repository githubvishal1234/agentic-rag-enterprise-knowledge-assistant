"""A company's own data: download all of it, or delete all of it."""

import csv
import io
import json
import os
import tempfile
import time
import zipfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from app.agents.rag_agent import conversation_turns
from app.core.audit import note
from app.core.auth import is_operator, require_member, workspace

router = APIRouter()


def require_owner(request: Request) -> dict:
    user = require_member(request)
    if user["role"] != "owner":
        raise HTTPException(403, "Only an owner can do this")
    return user


def export_zip(request: Request, workspace_id: str) -> str:
    """A zip of the company's documents, people, groups, conversations and
    question log. Returns the path of a temporary file."""

    platform = request.app.state.platform
    state = workspace(request)
    people = platform.users(workspace_id)
    emails = {f"user:{p['id']}": p["email"] for p in people}
    names = {p["id"]: p["email"] for p in people}
    groups = platform.groups(workspace_id)

    company = {
        "company": platform.workspace(workspace_id)["name"],
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "people": [{k: p[k] for k in ("name", "email", "role", "created")} for p in people],
        "groups": [
            {"name": g["name"], "members": [names[m] for m in g["members"] if m in names],
             "can_read": g["documents"]}
            for g in groups
        ],
    }

    conversations = []
    for row in state.activity._all("SELECT thread_id, owner, at FROM conversations ORDER BY at"):
        messages = state.agent.get_state({"configurable": {"thread_id": row["thread_id"]}}).values.get("messages", [])
        conversations.append({
            "started": row["at"], "person": emails.get(row["owner"]),
            "turns": [
                {"question": t["question"], "answer": t["answer"],
                 "sources": sorted({c["source"] for c in t["citations"]})}
                for t in conversation_turns(messages)
            ],
        })

    questions = io.StringIO()
    writer = csv.writer(questions)
    writer.writerow(["time", "question", "status", "seconds", "input_tokens", "output_tokens", "rating"])
    for q in reversed(state.activity.recent_queries(limit=1_000_000)):
        writer.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(q["at"])), q["question"], q["status"],
                         round(q["seconds"], 1), q["input_tokens"], q["output_tokens"], q["rating"]])

    handle, path = tempfile.mkstemp(suffix=".zip")
    os.close(handle)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("company.json", json.dumps(company, indent=1, ensure_ascii=False))
        archive.writestr("conversations.json", json.dumps(conversations, indent=1, ensure_ascii=False))
        archive.writestr("questions.csv", questions.getvalue())
        history = io.StringIO()
        writer = csv.writer(history)
        writer.writerow(["time", "who", "change"])
        for change in reversed(state.activity.changes(limit=1_000_000)):
            writer.writerow([time.strftime("%Y-%m-%d %H:%M", time.localtime(change["at"])), change["actor"], change["action"]])
        archive.writestr("changes.csv", history.getvalue())
        documents = state.data_dir / "documents"
        if documents.exists():
            for file in sorted(documents.iterdir()):
                if file.is_file():
                    archive.write(file, f"documents/{file.name}")
    return path


@router.get("/account/export")
def export(request: Request):
    """Everything the company has stored, as one zip. Owners only."""

    user = require_owner(request)
    note(request, "Downloaded all the company's data")
    path = export_zip(request, user["workspace_id"])
    return FileResponse(
        path, media_type="application/zip", filename="company-export.zip",
        background=BackgroundTask(os.unlink, path),
    )


class Confirm(BaseModel):
    company: str


@router.delete("/account/company")
def delete_company(body: Confirm, request: Request):
    """Delete the company and everything it stored. Can't be undone. Owners
    only, and they must type the company's name."""

    user = require_owner(request)
    platform = request.app.state.platform
    if body.company.strip() != platform.workspace(user["workspace_id"])["name"]:
        raise HTTPException(400, "Type the company's name exactly to confirm")
    if is_operator(user):
        raise HTTPException(400, "This is the operator's company and can't be deleted here")
    erase(request, user["workspace_id"])
    request.session.clear()
    return {"deleted": True}


def erase(request: Request, workspace_id: str) -> None:
    request.app.state.workspaces.delete(workspace_id)
    request.app.state.platform.delete_workspace(workspace_id)


class Retention(BaseModel):
    # None keeps conversations; otherwise they're deleted after this many days.
    days: int | None = Field(default=None, ge=1, le=3650)


@router.put("/account/retention")
def set_retention(body: Retention, request: Request):
    """How long conversations and the question log are kept. Admins only."""

    from app.core.auth import is_admin

    user = require_member(request)
    if not is_admin(user["role"]):
        raise HTTPException(403, "Only admins can do this")
    request.app.state.platform.set_retention(user["workspace_id"], body.days)
    state = workspace(request)
    deleted = state.purge(body.days) if body.days else 0
    note(request, f"Set conversations to be deleted after {body.days} days" if body.days else "Set conversations to be kept")
    return {"days": body.days, "deleted": deleted}
