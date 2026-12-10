"""The application: startup, middleware and routers."""

import logging
import secrets
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv

# Keys and settings from the project's .env (see .env.example). Variables
# already set in the environment win, so Docker and CI can override them.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite import SqliteSaver
from starlette.middleware.sessions import SessionMiddleware

from app.agents.rag_agent import build_agent
from app.api import activity, chat, documents
from app.core import auth
from app.core.security import RateLimiter, RequestContext, RequestLimits, set_up_logging
from app.core.settings import number_setting, setting
from app.rag.llm import has_credentials
from app.services.activity import ActivityLog
from app.services.embedding_service import EmbeddingService
from app.services.ingest_queue import IngestQueue
from app.services.table_extractor import extract_tables
from app.services.table_store import TableStore
from app.services.vector_store import FaissVectorStore

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    set_up_logging()
    number_setting("QUESTIONS_PER_MINUTE", 20)  # a bad value stops the start, not a question

    store = FaissVectorStore(EmbeddingService())
    # One lock for every read and write of the store. Uploads hold it only
    # while a group of files is saved.
    store_lock = Lock()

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

    app.state.data_dir = DATA_DIR
    app.state.store = store
    app.state.store_lock = store_lock
    app.state.tables = tables
    app.state.limiter = RateLimiter()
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

# The last one added runs first: context, then session, then limits.
app.add_middleware(RequestLimits)
# Signed session cookie (HTTP-only). Without ASSISTANT_SECRET a random key is
# used, so everyone is signed out whenever the server restarts.
app.add_middleware(
    SessionMiddleware,
    secret_key=setting("SECRET") or secrets.token_urlsafe(32),
    same_site="lax",
    https_only=setting("HTTPS_ONLY") == "1",
    max_age=8 * 60 * 60,
)
app.add_middleware(RequestContext)

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(activity.router)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "agentic-rag-enterprise-knowledge-assistant",
        "llm_configured": has_credentials(),
        "auth_required": auth.auth_required(),
    }


# Serve the built frontend (npm run build) from the same server. Mounted
# last so the API routes above take precedence.
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
