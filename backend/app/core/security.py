"""What stands in front of every request: size limits, rate limits, response
headers and the request log.

The middlewares are plain ASGI so streamed answers pass straight through.
"""

import json
import logging
import secrets
import time
from collections import deque
from threading import Lock

from fastapi import Depends, HTTPException, Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from app.core.auth import current_user, is_admin, require_member
from app.core.settings import number_setting

logger = logging.getLogger("app.requests")

MAX_JSON_BYTES = 1024 * 1024
# The web app sends at most 100 MB of files per request, plus form overhead.
MAX_UPLOAD_BYTES = 110 * 1024 * 1024
UPLOAD_PATHS = ("/ingest", "/ingest/batch")

LOGIN_FAILURES = 10
LOGIN_WINDOW = 15 * 60

# img-src matters most: an answer is Markdown written by a model that reads
# uploaded documents, and a remote image in it would be fetched by the
# reader's browser with whatever the document told the model to put in the URL.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; font-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


class RateLimiter:
    """At most `limit` events per `window` seconds for each key.

    ponytail: counts live in this process. With several server processes each
    has its own; move them to Redis then.
    """

    def __init__(self):
        self.events: dict[str, deque] = {}
        self.lock = Lock()

    def _recent(self, key: str, window: float, now: float) -> deque:
        events = self.events.get(key, deque())
        while events and events[0] <= now - window:
            events.popleft()
        if not events:
            self.events.pop(key, None)
        return events

    def wait(self, key: str, limit: int, window: float) -> int:
        """Seconds until another event is allowed; 0 if one is allowed now."""

        with self.lock:
            now = time.monotonic()
            events = self._recent(key, window, now)
            return 0 if len(events) < limit else int(events[0] + window - now) + 1

    def take(self, key: str, limit: int, window: float) -> int:
        """Like wait(), and counts the event if it is allowed."""

        with self.lock:
            now = time.monotonic()
            if len(self.events) > 10_000:
                for other in list(self.events):
                    self._recent(other, max(window, LOGIN_WINDOW), now)
            events = self._recent(key, window, now)
            if len(events) >= limit:
                return int(events[0] + window - now) + 1
            events.append(now)
            self.events[key] = events
            return 0


def too_many(message: str, seconds: int) -> HTTPException:
    return HTTPException(429, message, headers={"Retry-After": str(seconds)})


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limit_questions(request: Request, user: dict = Depends(require_member)) -> None:
    """Questions cost money and time, so each person gets a steady share.

    Counted per person, so an office behind one address isn't limited as one.
    """

    key = user["id"]
    seconds = request.app.state.limiter.take(
        f"question:{key}", number_setting("QUESTIONS_PER_MINUTE", 20), 60
    )
    if seconds:
        raise too_many(f"That's a lot of questions at once. Try again in {seconds} seconds.", seconds)

    limit = request.app.state.platform.workspace(user["workspace_id"])["max_questions_month"]
    if limit is not None:
        from app.core.auth import workspace

        if workspace(request).activity.usage_since(month_start())["questions"] >= limit:
            raise HTTPException(
                429, f"Your company has asked its {limit} questions for this month. Ask its owner to change the plan."
            )


def month_start() -> float:
    """Midnight on the first of this month, server time."""

    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, 1, 0, 0, 0, 0, 0, -1))


def owner(request: Request) -> str:
    """Who a conversation belongs to: the signed-in person."""

    return f"user:{require_member(request)['id']}"


class RequestLimits:
    """Refuses bodies that are too large, and uploads from people who may not
    upload, before anything is read into memory or onto disk."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        limit = MAX_JSON_BYTES
        if scope["path"].rstrip("/") in UPLOAD_PATHS:
            limit = MAX_UPLOAD_BYTES
            user = current_user(Request(scope))
            if user is None or not is_admin(user["role"]):
                problem = (401, "Sign in to continue") if user is None else (403, "Only admins can do this")
                return await JSONResponse({"detail": problem[1]}, problem[0])(scope, receive, send)

        too_large = f"The request is larger than {limit // 1024 // 1024} MB"
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            return await JSONResponse({"detail": too_large}, 413)(scope, receive, send)

        received = 0

        async def counted():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                # Chunked bodies declare no length.
                raise HTTPException(413, too_large)
            return message

        await self.app(scope, counted, send)


class RequestContext:
    """Adds security headers and writes one log line per request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = time.monotonic()
        request_id = secrets.token_hex(8)
        status = 500

        async def decorated(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                # The API docs page loads its script from a CDN.
                if scope["path"] not in ("/docs", "/redoc"):
                    headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            await send(message)

        try:
            await self.app(scope, receive, decorated)
        finally:
            # The route's pattern, not the address: no conversation ids or
            # file names in the log.
            route = scope.get("route")
            logger.info("request", extra={"fields": {
                "request_id": request_id,
                "method": scope["method"],
                "route": getattr(route, "path", None) or "static",
                "status": status,
                "ms": round((time.monotonic() - started) * 1000),
            }})


class JsonLines(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def set_up_logging() -> None:
    """The app's own log as JSON lines on stderr."""

    log = logging.getLogger("app")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLines())
        log.addHandler(handler)
    log.setLevel(logging.INFO)
    # Replaced by app.requests, which leaves out ids and file names.
    logging.getLogger("uvicorn.access").disabled = True
