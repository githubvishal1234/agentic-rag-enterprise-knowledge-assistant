from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.api import chat
from app.services.embedding_service import EmbeddingService


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    """Tests ignore any provider or sign-in settings from a local .env."""
    for name in [
        "ANTHROPIC_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY", "OPENAI_API_KEY",
        "ASSISTANT_QUESTIONS_PER_MINUTE", "ASSISTANT_SIGNUP",
    ]:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def docs_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "sample"


@pytest.fixture(scope="session")
def embedding_service() -> EmbeddingService:
    # Loading the model is slow, so share one instance across tests.
    return EmbeddingService()


@pytest.fixture
def client(tmp_path, monkeypatch, embedding_service):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "EmbeddingService", lambda: embedding_service)
    monkeypatch.setattr(chat, "has_credentials", lambda: True)
    monkeypatch.setattr(
        chat,
        "generate_answer",
        lambda question, chunks: {"answer": "stub answer", "citations": []},
    )

    with TestClient(main.app) as client:
        # Signed in as the owner of a new company, unless a test signs out.
        assert client.post("/signup", json=OWNER).status_code == 200
        yield client


OWNER = {"company": "Northwind", "name": "Olivia Owner", "email": "owner@example.com", "password": "owner-password-1"}


def workspace_of(client):
    """The signed-in person's company workspace (documents, store, agent...)."""
    me = client.get("/me").json()
    return main.app.state.workspaces.get(me["workspace"]["id"])


@pytest.fixture
def workspace(client):
    return workspace_of(client)


@contextmanager
def restarted_app(email=OWNER["email"], password=OWNER["password"]):
    """The app started again (as after a server restart), signed in."""
    with TestClient(main.app) as client:
        assert client.post("/login", json={"email": email, "password": password}).status_code == 200
        yield client


def join(owner_client, role="member", email="member@example.com", name="Max Member"):
    """Someone invited into the owner's company, signed in in their own browser."""
    token = owner_client.post("/team/invites", json={"role": role}).json()["token"]
    browser = TestClient(main.app)  # shares the running app, not the cookies
    response = browser.post(f"/invites/{token}/accept", json={"name": name, "email": email, "password": "member-password-1"})
    assert response.status_code == 200, response.text
    return browser
