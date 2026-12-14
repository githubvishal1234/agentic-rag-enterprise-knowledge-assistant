"""A company downloading all of its data, and deleting it."""

import csv
import io
import json
import zipfile

import pytest
from conftest import OWNER, join, workspace_of
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_agent import model  # noqa: F401

from app import main


@pytest.fixture
def globex(client, monkeypatch):
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    other = TestClient(main.app)
    other.post("/signup", json={"company": "Globex", "name": "Gina", "email": "gina@globex.example",
                                "password": "globex-password"})
    return other


def test_export(client, model):  # noqa: F811
    client.post("/ingest", files={"file": ("policy.txt", b"Leave is 22 days.")})
    hr = client.post("/groups", json={"name": "HR"}).json()
    member = join(client)
    client.put(f"/groups/{hr['id']}/members", json={"user_ids": [member.get("/me").json()["user"]["id"]]})
    model.replies = [AIMessage("22 days.")]
    member.post("/chat", json={"message": "How much leave?"})

    response = client.get("/account/export")
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == [
        "changes.csv", "company.json", "conversations.json", "documents/policy.txt", "questions.csv",
    ]
    assert "Created the group HR" in archive.read("changes.csv").decode()
    assert archive.read("documents/policy.txt") == b"Leave is 22 days."

    company = json.loads(archive.read("company.json"))
    assert company["company"] == "Northwind"
    assert {p["email"] for p in company["people"]} == {OWNER["email"], "member@example.com"}
    assert "password" not in archive.read("company.json").decode()
    assert company["groups"] == [{"name": "HR", "members": ["member@example.com"], "can_read": []}]

    [conversation] = json.loads(archive.read("conversations.json"))
    assert conversation["person"] == "member@example.com"
    assert conversation["turns"][0]["question"] == "How much leave?" and conversation["turns"][0]["answer"] == "22 days."

    rows = list(csv.reader(io.StringIO(archive.read("questions.csv").decode())))
    assert rows[0][1] == "question" and rows[1][1] == "How much leave?"


def test_only_owners_export_or_delete(client):
    admin = join(client, role="admin", email="admin@example.com")
    assert admin.get("/account/export").status_code == 403
    assert admin.request("DELETE", "/account/company", json={"company": "Northwind"}).status_code == 403


def test_deleting_a_company(globex, client):
    globex.post("/ingest", files={"file": ("plans.txt", b"Globex plans.")})
    join(globex, email="m@globex.example")
    folder = workspace_of(globex).data_dir
    client.post("/ingest", files={"file": ("mine.txt", b"Northwind file.")})

    assert globex.request("DELETE", "/account/company", json={"company": "Globe"}).status_code == 400
    assert globex.request("DELETE", "/account/company", json={"company": "Globex"}).json() == {"deleted": True}

    assert not folder.exists()
    assert globex.get("/documents").status_code == 401
    for email, password in [("gina@globex.example", "globex-password"), ("m@globex.example", "member-password-1")]:
        assert TestClient(main.app).post("/login", json={"email": email, "password": password}).status_code == 401
    # The email can be used again, and other companies are untouched.
    assert [d["source"] for d in client.get("/documents").json()] == ["mine.txt"]
    assert TestClient(main.app).post("/signup", json={
        "company": "Globex again", "name": "Gina", "email": "gina@globex.example", "password": "globex-password",
    }).status_code == 200


def test_the_operator_can_delete_a_company_but_not_their_own(globex, client, monkeypatch):
    monkeypatch.setenv("ASSISTANT_OPERATOR_EMAILS", OWNER["email"])
    globex_id = globex.get("/me").json()["workspace"]["id"]
    own_id = client.get("/me").json()["workspace"]["id"]

    assert client.request("DELETE", f"/operator/workspaces/{own_id}", json={"company": "Northwind"}).status_code == 400
    assert client.request("DELETE", "/account/company", json={"company": "Northwind"}).status_code == 400
    assert globex.request("DELETE", f"/operator/workspaces/{own_id}", json={"company": "Northwind"}).status_code == 403
    assert client.request("DELETE", f"/operator/workspaces/{globex_id}", json={"company": "Globex"}).status_code == 200
    assert [c["name"] for c in client.get("/operator/workspaces").json()] == ["Northwind"]


def test_old_conversations_are_deleted_after_the_retention_period(client, model):  # noqa: F811
    import sqlite3
    import time

    model.replies = [AIMessage("Old answer."), AIMessage("New answer.")]
    old = client.post("/chat", json={"message": "Old question"}).json()["thread_id"]
    new = client.post("/chat", json={"message": "New question"}).json()["thread_id"]
    state = workspace_of(client)
    long_ago = time.time() - 40 * 86400
    with sqlite3.connect(state.activity.path) as db:
        db.execute("UPDATE conversations SET at = ? WHERE thread_id = ?", (long_ago, old))
        db.execute("UPDATE queries SET at = ? WHERE thread_id = ?", (long_ago, old))

    member = join(client)
    assert member.put("/account/retention", json={"days": 30}).status_code == 403
    assert client.put("/account/retention", json={"days": 0}).status_code == 422
    assert client.put("/account/retention", json={"days": 30}).json() == {"days": 30, "deleted": 1}

    assert client.get(f"/chat/{old}").status_code == 404
    assert not state.agent.get_state({"configurable": {"thread_id": old}}).values.get("messages")
    assert client.get(f"/chat/{new}").status_code == 200
    assert [q["question"] for q in client.get("/admin/queries").json()] == ["New question"]
    assert client.get("/settings").json()["retention_days"] == 30
    # The history of changes is kept: it's the security record.
    assert any("deleted after 30 days" in c["action"] for c in client.get("/admin/changes").json())

    assert client.put("/account/retention", json={"days": None}).json() == {"days": None, "deleted": 0}


def test_retention_runs_daily_when_the_company_uses_the_app(client, model):  # noqa: F811
    import sqlite3
    import time

    model.replies = [AIMessage("Old answer.")]
    old = client.post("/chat", json={"message": "Old question"}).json()["thread_id"]
    state = workspace_of(client)
    company = client.get("/me").json()["workspace"]["id"]
    main.app.state.platform.set_retention(company, 7)
    with sqlite3.connect(state.activity.path) as db:
        db.execute("UPDATE conversations SET at = ?", (time.time() - 10 * 86400,))
        db.execute("UPDATE queries SET at = ?", (time.time() - 10 * 86400,))

    main.app.state.workspaces.purged.pop(company, None)  # as if a day has passed
    assert client.get(f"/chat/{old}").status_code == 404
