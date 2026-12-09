import os
import secrets
import shutil
import logging
import sqlite3
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

import json

import anthropic
from dotenv import load_dotenv

# Keys and settings from the project's .env (see .env.example). Variables
# already set in the environment win, so Docker and CI can override them.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
import openai
from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.sessions import SessionMiddleware

from app.core import auth
from app.core.auth import require_admin, require_user
from app.agents.rag_agent import (
    GAVE_UP_ANSWER,
    NO_ANSWER,
    build_agent,
    conversation_turns,
    summarize_turn,
    turn_usage,
)
from app.api import activity as activity_api
from app.rag.generator import generate_answer
from app.rag.llm import has_credentials, model_name
from app.services.activity import ActivityLog, answer_status
from app.services.embedding_service import EmbeddingService
from app.services.ingest_queue import IngestQueue
from app.services.table_extractor import extract_tables
from app.services.table_store import TableStore
from app.services.vector_store import FaissVectorStore

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"
MAX_FILES_PER_REQUEST = 100

logger = logging.getLogger(__name__)

# ponytail: one lock for every store read/write; ingesting a large file
# blocks queries until it finishes. Use a read/write lock if that hurts.
store_lock = Lock()


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = FaissVectorStore(EmbeddingService())

    if (DATA_DIR / "vectorstore" / "index.faiss").exists():
        store.load(str(DATA_DIR / "vectorstore"))

    # Conversations persist in SQLite so threads survive restarts. FastAPI
    # runs handlers in worker threads; SqliteSaver locks the connection.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        DATA_DIR / "conversations.sqlite", check_same_thread=False
    )

    tables = TableStore(DATA_DIR / "tables.sqlite")
    # Read the tables of documents added before tables were supported.
    for source in {d.metadata["source"] for d in store.documents} - tables.sources():
        path = DATA_DIR / "documents" / Path(source).name
        try:
            tables.add(source, extract_tables(str(path)) if path.exists() else [])
        except Exception:
            logger.exception("Could not read tables in %s", source)

    app.state.store = store
    app.state.tables = tables
    app.state.activity = ActivityLog(DATA_DIR / "app.sqlite")
    app.state.agent = build_agent(store, store_lock, SqliteSaver(connection), tables)
    app.state.uploads = IngestQueue(DATA_DIR, store, store_lock, tables, app.state.activity)
    yield
    app.state.uploads.stop()
    connection.close()


app = FastAPI(
    title="Agentic RAG Enterprise Knowledge Assistant",
    version="0.1.0",
    description="Enterprise AI knowledge and data assistant",
    lifespan=lifespan,
)

# Signed session cookie (HTTP-only). Without POLICY_DESK_SECRET a random key
# is used, so everyone is signed out whenever the server restarts.
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("POLICY_DESK_SECRET") or secrets.token_urlsafe(32),
    same_site="lax",
    https_only=os.environ.get("POLICY_DESK_HTTPS_ONLY") == "1",
    max_age=8 * 60 * 60,
)
app.include_router(auth.router)
app.include_router(activity_api.router)


class QueryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1)
    k: int = Field(default=4, ge=1, le=20)


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    message: str = Field(min_length=1)
    thread_id: str | None = None


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "agentic-rag-enterprise-knowledge-assistant",
        "llm_configured": has_credentials(),
        "auth_required": auth.auth_required(),
    }


def require_credentials() -> None:
    if not has_credentials():
        raise HTTPException(
            503,
            "The server has no LLM configured. Set ANTHROPIC_API_KEY, or "
            "LLM_PROVIDER=openai with LLM_MODEL (see RUNNING.md), and "
            "restart the server.",
        )


@app.get("/documents", dependencies=[Depends(require_user)])
def documents():
    with store_lock:
        counts = Counter(
            document.metadata["source"]
            for document in app.state.store.documents
        )

    table_counts = Counter(table["source"] for table in app.state.tables.tables())
    listing = []

    for source, chunks in sorted(counts.items()):
        # Size and date come from the stored upload; None if it's missing.
        path = DATA_DIR / "documents" / Path(source).name
        stat = path.stat() if path.exists() else None
        listing.append({
            "source": source,
            "chunks": chunks,
            "tables": table_counts[source],
            "size_bytes": stat.st_size if stat else None,
            "uploaded_at": stat.st_mtime if stat else None,
        })

    return listing


@app.get("/documents/{source}/chunks", dependencies=[Depends(require_user)])
def document_chunks(source: str):
    """A document's passages in order, for previewing a cited source."""

    with store_lock:
        chunks = [
            {"text": document.page_content, **document.metadata}
            for document in app.state.store.documents
            if document.metadata["source"] == source
        ]

    if not chunks:
        raise HTTPException(404, f"{source} is not in the knowledge base")

    return sorted(chunks, key=lambda chunk: chunk["chunk_id"])


@app.post("/ingest")
def ingest(file: UploadFile, role: str = Depends(require_admin)):
    """Add one document (or a .zip) and wait until it is searchable."""

    job = app.state.uploads.submit([file], role)
    job["done"].wait()
    files = [entry for entry in job["files"] if entry["status"] != "unpacked"]

    if len(files) == 1 and files[0]["status"] != "added":
        raise HTTPException(files[0]["code"] or 422, files[0]["error"])

    added = [entry for entry in files if entry["status"] == "added"]
    return {
        "source": file.filename and Path(file.filename).name,
        "chunks": sum(entry["chunks"] for entry in added),
        "tables": sum(entry["tables"] for entry in added),
        **({"files": app.state.uploads.snapshot(job)["files"]} if len(files) > 1 else {}),
    }


@app.post("/ingest/batch", status_code=202)
def ingest_batch(files: list[UploadFile], role: str = Depends(require_admin)):
    """Queue many documents (and .zip files) and return at once. Follow the
    job with GET /ingest/jobs/{id}."""

    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(413, f"Send at most {MAX_FILES_PER_REQUEST} files per request")

    return app.state.uploads.snapshot(app.state.uploads.submit(files, role))


@app.get("/ingest/jobs", dependencies=[Depends(require_admin)])
def ingest_jobs():
    """Recent upload jobs, newest first, e.g. to pick up after a page reload."""

    return [
        {**job, "files": [entry for entry in job["files"] if entry["status"] != "added"]}
        for job in app.state.uploads.recent()
    ]


@app.get("/ingest/jobs/{job_id}", dependencies=[Depends(require_admin)])
def ingest_job(job_id: str):
    job = app.state.uploads.get(job_id)
    if job is None:
        raise HTTPException(404, "No such upload job")
    return job


@app.delete("/documents/{source}", dependencies=[Depends(require_admin)])
def delete_document(source: str):
    store = app.state.store

    with store_lock:
        removed = store.remove_source(source)

        if not removed:
            raise HTTPException(404, f"{source} is not in the knowledge base")

        app.state.tables.remove(source)
        vectorstore_dir = DATA_DIR / "vectorstore"
        if store.documents:
            store.save(str(vectorstore_dir))
        else:
            shutil.rmtree(vectorstore_dir, ignore_errors=True)

        # Base name only, as in /ingest, so this can't reach outside the folder.
        (DATA_DIR / "documents" / Path(source).name).unlink(missing_ok=True)

    return {"source": source, "removed_chunks": removed}


@app.post("/query", dependencies=[Depends(require_user)])
def query(request: QueryRequest):
    with store_lock:
        chunks = app.state.store.hybrid_search(
            request.question,
            k=request.k,
        )

    if not chunks:
        return {
            "answer": "No documents have been ingested yet.",
            "citations": [],
            "sources": [],
        }

    require_credentials()

    try:
        result = generate_answer(request.question, chunks)
    except (anthropic.APIError, openai.APIError) as error:
        raise HTTPException(502, f"LLM request failed: {error}")

    return {
        **result,
        "sources": [
            {**chunk["metadata"], "score": chunk["score"]}
            for chunk in chunks
        ],
    }


class QuestionLog:
    """Records one question when it ends, however it ends."""

    def __init__(self, request: ChatRequest, thread_id: str, role: str):
        self.started = time.monotonic()
        self.entry = {
            "thread_id": thread_id, "question": request.message, "role": role, "model": model_name(),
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

    def failed(self, error: str) -> str:
        self.entry.update(status="error", error=error)
        return error

    def save(self) -> None:
        try:
            app.state.activity.query(**self.entry, seconds=time.monotonic() - self.started)
        except sqlite3.Error:
            # An answer matters more than its log entry.
            logger.exception("Could not log a question")


@app.post("/chat")
def chat(request: ChatRequest, role: str = Depends(require_user)):
    require_credentials()
    thread_id = request.thread_id or str(uuid4())
    log = QuestionLog(request, thread_id, role)

    try:
        state = app.state.agent.invoke(
            {"messages": [{"role": "user", "content": request.message}]},
            {"configurable": {"thread_id": thread_id}},
        )
        result = summarize_turn(state["messages"])
        log.done(state["messages"], result)
    except (anthropic.APIError, openai.APIError) as error:
        raise HTTPException(502, log.failed(f"LLM request failed: {error}"))
    except GraphRecursionError:
        raise HTTPException(500, log.failed("The agent took too many steps"))
    except Exception as error:
        log.failed(f"{type(error).__name__}: {error}")
        raise
    finally:
        log.save()

    return {"thread_id": thread_id, **result, "rating": None, "rateable": True}


@app.post("/chat/stream")
def chat_stream(request: ChatRequest, role: str = Depends(require_user)):
    """Like /chat, as Server-Sent Events while the agent works:
    {"type": "tool", "name", "input"} for each tool call, {"type": "text",
    "delta"} for answer text, then {"type": "done", ...same body as /chat}
    or {"type": "error", "detail"}.
    """

    require_credentials()
    thread_id = request.thread_id or str(uuid4())
    config = {"configurable": {"thread_id": thread_id, "stream_text": True}}
    log = QuestionLog(request, thread_id, role)

    def event(data: dict) -> str:
        return f"data: {json.dumps(data)}\n\n"

    def events():
        try:
            for mode, chunk in app.state.agent.stream(
                {"messages": [{"role": "user", "content": request.message}]},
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

            messages = app.state.agent.get_state(config).values["messages"]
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
        except (anthropic.APIError, openai.APIError) as error:
            yield event({"type": "error", "detail": log.failed(f"LLM request failed: {error}")})
        except GraphRecursionError:
            yield event({"type": "error", "detail": log.failed("The agent took too many steps")})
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


@app.get("/chat/{thread_id}", dependencies=[Depends(require_user)])
def chat_history(thread_id: str):
    state = app.state.agent.get_state({"configurable": {"thread_id": thread_id}})
    messages = state.values.get("messages", [])

    if not messages:
        raise HTTPException(404, "Conversation not found")

    # Answers from before the log existed can't be rated.
    ratings = app.state.activity.ratings(thread_id)

    return {
        "thread_id": thread_id,
        "turns": [
            {**turn, "rating": ratings.get(turn["answer_id"]), "rateable": turn["answer_id"] in ratings}
            for turn in conversation_turns(messages)
        ],
    }


# Serve the built frontend (npm run build) from the same server. Mounted
# last so the API routes above take precedence.
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
