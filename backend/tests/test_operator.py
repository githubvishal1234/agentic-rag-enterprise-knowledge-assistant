"""The service operator: every company's usage, plan limits and suspension."""

import io
import zipfile

import pytest
from conftest import OWNER, join
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_agent import model  # noqa: F401

from app import main


@pytest.fixture
def operator(client, monkeypatch):
    """The first company's owner runs the service; a second company signed up."""

    monkeypatch.setenv("ASSISTANT_OPERATOR_EMAILS", f" {OWNER['email'].upper()} , other@example.com")
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    customer = TestClient(main.app)
    customer.post("/signup", json={"company": "Globex", "name": "Gina", "email": "gina@globex.example",
                                   "password": "globex-password"})
    return client, customer


def company_id(client):
    return client.get("/me").json()["workspace"]["id"]


def test_only_operators_see_the_console(operator):
    owner, customer = operator
    assert owner.get("/me").json()["operator"] is True
    assert customer.get("/me").json()["operator"] is False
    assert customer.get("/operator/workspaces").status_code == 403
    assert customer.patch(f"/operator/workspaces/{company_id(owner)}", json={"status": "suspended"}).status_code == 403


def test_usage_per_company(operator, model):  # noqa: F811
    owner, customer = operator
    customer.post("/ingest", files={"file": ("a.txt", b"Globex notes.")})
    model.replies = [AIMessage("Hi.")]
    customer.post("/chat", json={"message": "Hello"})

    listed = {c["name"]: c for c in owner.get("/operator/workspaces").json()}
    assert set(listed) == {"Northwind", "Globex"}
    globex = listed["Globex"]
    assert globex["users"] == 1 and globex["status"] == "active"
    assert globex["usage"]["documents"] == 1 and globex["usage"]["questions"] == 1
    assert listed["Northwind"]["usage"] == {"documents": 0, "questions": 0, "tokens": 0, "last_question": None}


def test_suspending_a_company(operator):
    owner, customer = operator
    globex = company_id(customer)
    assert owner.patch(f"/operator/workspaces/{globex}", json={"status": "suspended"}).json()["status"] == "suspended"

    assert customer.get("/me").json()["workspace"]["status"] == "suspended"  # the app can say why
    for path in ("/documents", "/stats", "/team"):
        assert customer.get(path).status_code == 403
    assert customer.post("/chat", json={"message": "Hi"}).status_code == 403

    owner.patch(f"/operator/workspaces/{globex}", json={"status": "active"})
    assert customer.get("/documents").status_code == 200

    assert owner.patch(f"/operator/workspaces/{company_id(owner)}", json={"status": "suspended"}).status_code == 400
    assert owner.patch("/operator/workspaces/nope", json={"plan": "x"}).status_code == 404
    assert owner.patch(f"/operator/workspaces/{globex}", json={"status": "deleted"}).status_code == 422


def test_people_limit(operator):
    owner, customer = operator
    owner.patch(f"/operator/workspaces/{company_id(customer)}", json={"plan": "Team", "max_users": 2})

    token = customer.post("/team/invites", json={"role": "member"}).json()["token"]
    late = customer.post("/team/invites", json={"role": "member"}).json()["token"]
    accepted = TestClient(main.app).post(f"/invites/{token}/accept", json={
        "name": "A", "email": "a@globex.example", "password": "a-password-123"})
    assert accepted.status_code == 200

    # Full: no new invitations, and earlier ones can't be used.
    assert customer.post("/team/invites", json={"role": "member"}).status_code == 403
    refused = TestClient(main.app).post(f"/invites/{late}/accept", json={
        "name": "B", "email": "b@globex.example", "password": "b-password-123"})
    assert refused.status_code == 403 and "allows 2 people" in refused.json()["detail"]

    # A limit sent as null is removed.
    owner.patch(f"/operator/workspaces/{company_id(customer)}", json={"max_users": None})
    assert customer.post("/team/invites", json={"role": "member"}).status_code == 200


def test_document_limit_counts_files_inside_zips(operator):
    owner, customer = operator
    owner.patch(f"/operator/workspaces/{company_id(customer)}", json={"max_documents": 2})

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        for n in range(3):
            zipped.writestr(f"note_{n}.txt", f"Note {n}.")
    result = customer.post("/ingest", files={"file": ("notes.zip", archive.getvalue())}).json()

    statuses = sorted(f["status"] for f in result["files"] if f["status"] != "unpacked")
    assert statuses == ["added", "added", "failed"]
    assert len(customer.get("/documents").json()) == 2
    refused = customer.post("/ingest", files={"file": ("more.txt", b"x")})
    assert refused.status_code == 403 and "allows 2 documents" in refused.json()["detail"]
    assert owner.post("/ingest", files={"file": ("mine.txt", b"x")}).status_code == 200  # other companies unaffected


def test_monthly_question_limit(operator, model):  # noqa: F811
    owner, customer = operator
    owner.patch(f"/operator/workspaces/{company_id(customer)}", json={"max_questions_month": 1})
    model.replies = [AIMessage("One.")]
    assert customer.post("/chat", json={"message": "First"}).status_code == 200

    member = join(customer, email="m@globex.example")  # the limit is the company's, not per person
    for path, body in [("/chat", {"message": "Again"}), ("/chat/stream", {"message": "Again"}), ("/query", {"question": "Again"})]:
        response = member.post(path, json=body)
        assert response.status_code == 429 and "1 questions for this month" in response.json()["detail"]


def test_self_service_companies_get_default_limits(client, monkeypatch):
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    monkeypatch.setenv("ASSISTANT_DEFAULT_MAX_USERS", "3")
    monkeypatch.setenv("ASSISTANT_DEFAULT_MAX_QUESTIONS_MONTH", "100")
    trial = TestClient(main.app)
    trial.post("/signup", json={"company": "Trial", "name": "T", "email": "t@trial.example", "password": "trial-password"})
    workspace = trial.get("/me").json()["workspace"]
    assert (workspace["max_users"], workspace["max_documents"], workspace["max_questions_month"]) == (3, None, 100)
    # The first company (the operator's) has none.
    assert client.get("/me").json()["workspace"]["max_users"] is None
