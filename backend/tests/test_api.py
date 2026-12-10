from fastapi.testclient import TestClient

from app import main
from app.api import chat


def upload(client, path):
    with path.open("rb") as file:
        return client.post("/ingest", files={"file": (path.name, file)})


def test_health(client):
    assert client.get("/health").json()["status"] == "healthy"


def test_query_before_ingest(client):
    response = client.post("/query", json={"question": "Leave policy?"})

    assert response.status_code == 200
    assert response.json()["sources"] == []


def test_ingest_and_query(client, docs_dir, tmp_path):
    response = upload(client, docs_dir / "company_it_policy.txt")

    assert response.status_code == 200
    assert response.json()["chunks"] > 0
    assert (tmp_path / "vectorstore" / "index.faiss").exists()

    duplicate = upload(client, docs_dir / "company_it_policy.txt")
    assert duplicate.status_code == 409

    response = client.post(
        "/query",
        json={"question": "How do I protect my laptop?", "k": 2},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "stub answer"
    assert len(body["sources"]) == 2
    assert body["sources"][0]["source"] == "company_it_policy.txt"


def test_store_reloads_on_startup(client, docs_dir):
    upload(client, docs_dir / "leave_policy.pdf")

    # Restart the app: the lifespan should load the saved store.
    with TestClient(main.app) as restarted:
        response = restarted.post("/query", json={"question": "Annual leave?"})

    assert response.json()["sources"][0]["source"] == "leave_policy.pdf"


def test_rejects_unsupported_file(client, tmp_path):
    path = tmp_path / "data.json"
    path.write_text("a,b", encoding="utf-8")

    assert upload(client, path).status_code == 400


def test_rejects_blank_question(client):
    response = client.post("/query", json={"question": "   "})

    assert response.status_code == 422


def test_documents_lists_sources_with_chunk_counts(client, docs_dir):
    assert client.get("/documents").json() == []

    upload(client, docs_dir / "company_it_policy.txt")

    [document] = client.get("/documents").json()
    assert document["source"] == "company_it_policy.txt"
    assert document["chunks"] == 2
    assert document["size_bytes"] == (docs_dir / "company_it_policy.txt").stat().st_size
    assert document["uploaded_at"] > 0


def test_document_chunks_for_preview(client, docs_dir):
    upload(client, docs_dir / "leave_policy.pdf")

    chunks = client.get("/documents/leave_policy.pdf/chunks").json()

    assert [c["chunk_id"] for c in chunks] == list(range(len(chunks)))
    assert all(c["text"].strip() and c["page"] >= 1 for c in chunks)
    assert client.get("/documents/missing.txt/chunks").status_code == 404


def test_missing_api_key_returns_503(client, docs_dir, monkeypatch):
    upload(client, docs_dir / "company_it_policy.txt")
    monkeypatch.setattr(chat, "has_credentials", lambda: False)

    assert client.get("/health").json()["llm_configured"] is False

    for path, body in [("/query", {"question": "VPN?"}), ("/chat", {"message": "VPN?"})]:
        response = client.post(path, json=body)
        assert response.status_code == 503
        assert "ANTHROPIC_API_KEY" in response.json()["detail"]



def test_delete_document(client, docs_dir, tmp_path):
    upload(client, docs_dir / "company_it_policy.txt")
    upload(client, docs_dir / "leave_policy.pdf")

    response = client.delete("/documents/company_it_policy.txt")

    assert response.status_code == 200
    assert response.json()["removed_chunks"] == 2
    assert [d["source"] for d in client.get("/documents").json()] == ["leave_policy.pdf"]
    assert not (tmp_path / "documents" / "company_it_policy.txt").exists()
    assert client.delete("/documents/company_it_policy.txt").status_code == 404

    # The removal is saved: a restarted app doesn't bring it back.
    with TestClient(main.app) as restarted:
        assert [d["source"] for d in restarted.get("/documents").json()] == ["leave_policy.pdf"]
        restarted.delete("/documents/leave_policy.pdf")

    assert not (tmp_path / "vectorstore").exists()
    with TestClient(main.app) as restarted:
        assert restarted.get("/documents").json() == []
