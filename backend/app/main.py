"""The application: startup, middleware and routers."""

import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# Keys and settings from the project's .env (see .env.example). Variables
# already set in the environment win, so Docker and CI can override them.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.api import access, activity, branding, chat, company, documents, operator
from app.core import auth
from app.core.security import RateLimiter, RequestContext, RequestLimits, set_up_logging
from app.core.settings import number_setting, setting
from app.rag.llm import has_credentials
from app.services.embedding_service import EmbeddingService
from app.services.platform import Platform
from app.services.workspace import Workspaces

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    set_up_logging()
    number_setting("QUESTIONS_PER_MINUTE", 20)  # a bad value stops the start, not a question

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    app.state.data_dir = DATA_DIR
    app.state.platform = Platform(DATA_DIR / "platform.sqlite")
    # One embedding model, shared by every company's workspace.
    app.state.workspaces = Workspaces(DATA_DIR / "workspaces", EmbeddingService(), app.state.platform)
    app.state.limiter = RateLimiter()
    yield
    app.state.workspaces.close_all()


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
app.include_router(access.router)
app.include_router(branding.router)
app.include_router(operator.router)
app.include_router(company.router)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "agentic-rag-enterprise-knowledge-assistant",
        "llm_configured": has_credentials(),
    }


# Serve the built frontend (npm run build) from the same server. Mounted
# last so the API routes above take precedence.
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
