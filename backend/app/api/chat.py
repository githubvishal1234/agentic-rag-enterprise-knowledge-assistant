"""Questions and conversations."""

import json
import logging
import sqlite3
import time
from uuid import uuid4

import anthropic
import openai
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.errors import GraphRecursionError

from app.agents.rag_agent import (
    GAVE_UP_ANSWER,
    NO_ANSWER,
    conversation_turns,
    summarize_turn,
    turn_usage,
)
from app.core.auth import hidden_sources, is_admin, require_user, workspace
from app.core.security import limit_questions, owner
from app.rag.generator import generate_answer
from app.rag.llm import has_credentials, model_name
from app.schemas.chat import ChatRequest, QueryRequest
from app.services.activity import answer_status

logger = logging.getLogger(__name__)
router = APIRouter()

LLM_ERRORS = (anthropic.APIError, openai.APIError)
TOO_MANY_STEPS = "The agent took too many steps"


def require_credentials() -> None:
    if not has_credentials():
        raise HTTPException(
            503,
            "The server has no LLM configured. Set ANTHROPIC_API_KEY, or "
            "LLM_PROVIDER=openai with LLM_MODEL (see RUNNING.md), and "
            "restart the server.",
        )


def llm_problem(error: Exception) -> str:
    """What to tell the person asking. Provider messages can name the account,
    so they go to the log and the admin page only."""

    status = getattr(error, "status_code", None)
    if status == 429:
        return "The AI service has reached its usage limit. Wait a minute and try again."
    if status in (401, 403):
        return "The AI service rejected the server's key. An admin needs to check it."
    if status == 404:
        return "The AI service doesn't offer the configured model. An admin needs to check it."
    if isinstance(error, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return "The AI service can't be reached. Try again in a moment."
    return "The AI service couldn't answer. Try again in a moment."


# --- Who may read a conversation -------------------------------------------


def open_thread(request: Request, role: str, thread_id: str | None, create: bool) -> str:
    """The id of a conversation the signed-in person may use, or 404.

    A conversation belongs to the person who started it, within their
    company's workspace. Someone else's conversation answers 404, the same as
    one that doesn't exist.
    """

    state = workspace(request)
    me = owner(request)

    if thread_id is None:
        thread_id = str(uuid4())
        state.activity.claim(thread_id, me)
        return thread_id

    belongs_to = state.activity.owner(thread_id)
    if belongs_to is None:
        started = bool(state.agent.get_state(
            {"configurable": {"thread_id": thread_id}}
        ).values.get("messages"))
        if started:
            # From before conversations had owners.
            allowed = is_admin(role)
        else:
            allowed = create
            if create:
                belongs_to = state.activity.claim(thread_id, me)
                allowed = belongs_to == me
    else:
        allowed = belongs_to == me

    if not allowed:
        raise HTTPException(404, "Conversation not found")
    return thread_id


# --- Answering ---------------------------------------------------------------


class QuestionLog:
    """Records one question when it ends, however it ends."""

    def __init__(self, activity, body: ChatRequest, thread_id: str, role: str):
        self.activity = activity
        self.started = time.monotonic()
        self.entry = {
            "thread_id": thread_id, "question": body.message, "role": role, "model": model_name(),
            "answer_id": None, "input_tokens": None, "output_tokens": None, "citations": 0,
            "error": None, "tools": [], "status": "stopped",
        }

    def done(self, messages, result: dict) -> None:
        answer = result["answer"]
        self.entry.update(
            turn_usage(messages),
            answer_id=result["answer_id"],
            citations=len(result["citations"]),
            tools=[call["name"] for call in result["tool_calls"]],
            status=answer_status(answer, len(result["citations"]), answer in (GAVE_UP_ANSWER, NO_ANSWER)),
        )

    def failed(self, error: str) -> None:
        self.entry.update(status="error", error=error)

    def save(self) -> None:
        try:
            self.activity.query(**self.entry, seconds=time.monotonic() - self.started)
        except sqlite3.Error:
            # An answer matters more than its log entry.
            logger.exception("Could not log a question")


def answer_once(state, body: QueryRequest, hidden: frozenset[str] = frozenset()) -> dict:
    """Plain RAG: one search, one model call."""

    with state.store_lock:
        chunks = state.store.hybrid_search(body.question, k=body.k, exclude=hidden)

    if not chunks:
        return {
            "answer": "No documents have been ingested yet.",
            "citations": [],
            "sources": [],
        }

    require_credentials()

    try:
        result = generate_answer(body.question, chunks)
    except LLM_ERRORS as error:
        logger.warning("LLM request failed: %s", error)
        raise HTTPException(502, llm_problem(error))

    return {
        **result,
        "sources": [
            {**chunk["metadata"], "score": chunk["score"]}
            for chunk in chunks
        ],
    }


def answer_with_agent(
    state, body: ChatRequest, thread_id: str, role: str, hidden: frozenset[str] = frozenset()
) -> dict:
    """One agent turn in a conversation, logged."""

    log = QuestionLog(state.activity, body, thread_id, role)

    try:
        values = state.agent.invoke(
            {"messages": [{"role": "user", "content": body.message}]},
            {"configurable": {"thread_id": thread_id, "hidden_sources": sorted(hidden)}},
        )
        result = summarize_turn(values["messages"])
        log.done(values["messages"], result)
    except LLM_ERRORS as error:
        log.failed(f"LLM request failed: {error}")
        raise HTTPException(502, llm_problem(error))
    except GraphRecursionError:
        log.failed(TOO_MANY_STEPS)
        raise HTTPException(500, TOO_MANY_STEPS)
    except Exception as error:
        log.failed(f"{type(error).__name__}: {error}")
        raise
    finally:
        log.save()

    return {"thread_id": thread_id, **result, "rating": None, "rateable": True}


@router.post("/query", dependencies=[Depends(limit_questions)])
def query(body: QueryRequest, request: Request):
    return answer_once(workspace(request), body, hidden_sources(request))


@router.post("/chat", dependencies=[Depends(limit_questions)])
def chat(body: ChatRequest, request: Request, role: str = Depends(require_user)):
    require_credentials()
    thread_id = open_thread(request, role, body.thread_id, create=True)
    return answer_with_agent(workspace(request), body, thread_id, role, hidden_sources(request))


@router.post("/chat/stream", dependencies=[Depends(limit_questions)])
def chat_stream(body: ChatRequest, request: Request, role: str = Depends(require_user)):
    """Like /chat, as Server-Sent Events while the agent works:
    {"type": "tool", "name", "input"} for each tool call, {"type": "text",
    "delta"} for answer text, then {"type": "done", ...same body as /chat}
    or {"type": "error", "detail"}.
    """

    require_credentials()
    state = workspace(request)
    thread_id = open_thread(request, role, body.thread_id, create=True)
    config = {"configurable": {
        "thread_id": thread_id, "stream_text": True, "hidden_sources": sorted(hidden_sources(request)),
    }}
    log = QuestionLog(state.activity, body, thread_id, role)

    def event(data: dict) -> str:
        return f"data: {json.dumps(data)}\n\n"

    def events():
        try:
            for mode, chunk in state.agent.stream(
                {"messages": [{"role": "user", "content": body.message}]},
                config,
                stream_mode=["custom", "updates"],
            ):
                if mode == "custom":
                    yield event(chunk)
                elif "model" in chunk:
                    for message in chunk["model"]["messages"]:
                        for call in message.tool_calls:
                            yield event({
                                "type": "tool",
                                "name": call["name"],
                                "input": call["args"],
                            })

            messages = state.agent.get_state(config).values["messages"]
            result = summarize_turn(messages)
            log.done(messages, result)
            # Saved first: feedback may arrive as soon as the answer does.
            log.save()
            yield event({
                "type": "done",
                "thread_id": thread_id,
                **result,
                "rating": None,
                "rateable": True,
            })
            return
        except LLM_ERRORS as error:
            log.failed(f"LLM request failed: {error}")
            yield event({"type": "error", "detail": llm_problem(error)})
        except GraphRecursionError:
            log.failed(TOO_MANY_STEPS)
            yield event({"type": "error", "detail": TOO_MANY_STEPS})
        except Exception as error:
            logger.exception("A question failed")
            log.failed(f"{type(error).__name__}: {error}")
            yield event({"type": "error", "detail": "Something went wrong on the server"})
        finally:
            # Also when the reader leaves before the answer is complete.
            if log.entry["answer_id"] is None:
                log.save()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # Stop proxies from buffering the stream.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/{thread_id}")
def chat_history(thread_id: str, request: Request, role: str = Depends(require_user)):
    state = workspace(request)
    open_thread(request, role, thread_id, create=False)
    messages = state.agent.get_state(
        {"configurable": {"thread_id": thread_id}}
    ).values.get("messages", [])

    if not messages:
        raise HTTPException(404, "Conversation not found")

    # Answers from before the log existed can't be rated.
    ratings = state.activity.ratings(thread_id)

    return {
        "thread_id": thread_id,
        "turns": [
            {**turn, "rating": ratings.get(turn["answer_id"]), "rateable": turn["answer_id"] in ratings}
            for turn in conversation_turns(messages)
        ],
    }
