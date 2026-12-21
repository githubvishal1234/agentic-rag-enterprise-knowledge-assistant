"""Dashboard, admin, settings and feedback endpoints."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import hidden_sources, require_admin, require_member, require_user, workspace
from app.core.security import owner
from app.rag import llm

router = APIRouter()


class Feedback(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    answer_id: str = Field(min_length=1, max_length=100)
    rating: Literal["up", "down"] | None
    comment: str | None = Field(default=None, max_length=1000)


@router.put("/feedback", dependencies=[Depends(require_user)])
def feedback(body: Feedback, request: Request):
    log = workspace(request).activity
    thread_id = log.thread_of(body.answer_id)
    # Only whoever asked can rate the answer.
    if thread_id and log.owner(thread_id) not in (None, owner(request)):
        raise HTTPException(404, "That answer isn't in the log")
    if not log.rate(body.answer_id, body.rating, body.comment or None):
        raise HTTPException(404, "That answer isn't in the log")
    return {"answer_id": body.answer_id, "rating": body.rating}


@router.get("/stats", dependencies=[Depends(require_user)])
def stats(request: Request, days: int = Query(default=14, ge=1, le=90)):
    state = workspace(request)
    hidden = hidden_sources(request)
    tables = [table for table in state.tables.tables() if table["source"] not in hidden]
    passages = [d for d in state.store.documents if d.metadata["source"] not in hidden]
    return {
        **state.activity.stats(days),
        "documents": len({d.metadata["source"] for d in passages}),
        "passages": len(passages),
        "tables": len(tables),
        "table_rows": sum(table["row_count"] for table in tables),
        "llm_configured": llm.has_credentials(),
    }


@router.get("/admin/queries", dependencies=[Depends(require_admin)])
def queries(request: Request):
    return workspace(request).activity.recent_queries()


@router.get("/admin/changes", dependencies=[Depends(require_admin)])
def changes(request: Request):
    """Who changed what in the company, newest first."""
    return workspace(request).activity.changes()


@router.get("/admin/uploads", dependencies=[Depends(require_admin)])
def uploads(request: Request):
    return workspace(request).activity.recent_uploads()


@router.get("/settings")
def settings(request: Request):
    """How the server is set up. Never includes keys or passwords."""

    user = require_member(request)
    return {
        "role": user["role"],
        "workspace": request.app.state.platform.workspace(user["workspace_id"])["name"],
        "retention_days": request.app.state.platform.workspace(user["workspace_id"])["retention_days"],
        "provider": llm.provider(),
        "model": llm.model_name(),
        "llm_configured": llm.has_credentials(),
    }
