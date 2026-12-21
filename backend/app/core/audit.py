"""The company's history of changes, shown to its admins.

Written straight to the company's activity log, so recording a sign-in or
an operator's change doesn't load the company's search index.
"""

import logging

from fastapi import Request

from app.services.activity import ActivityLog

logger = logging.getLogger(__name__)


def record(request: Request, workspace_id: str, actor: str, action: str) -> None:
    try:
        folder = request.app.state.workspaces.folder(workspace_id)
        ActivityLog(folder / "app.sqlite").change(actor, action)
    except Exception:
        # The change itself has happened; losing its log line mustn't undo it.
        logger.exception("Could not record a change")


def note(request: Request, action: str) -> None:
    """Record a change by the signed-in person in their own company."""

    from app.core.auth import require_member

    user = require_member(request)
    record(request, user["workspace_id"], user["email"], action)
