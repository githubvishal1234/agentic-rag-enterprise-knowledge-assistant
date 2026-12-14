"""Limits, conversation ownership and what leaves the server."""

import json
import logging

import httpx2
import openai
import pytest
from conftest import join, workspace_of
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_agent import model, stream_events  # noqa: F401

from app import main
from app.core import security
from app.core.settings import number_setting, setting
from app.rag import llm


@pytest.fixture
def people(client):
    """Two members and an admin of one company, each in their own browser."""

    return [
        join(client, email="asha@example.com"),
        join(client, email="ben@example.com"),
        join(client, role="admin", email="admin@example.com"),
    ]


def test_conversations_belong_to_the_person_who_started_them(people, model):  # noqa: F811
    asha, ben, admin = people
    model.replies = [AIMessage("Private answer."), AIMessage("More.")]
    first = asha.post("/chat", json={"message": "Something private"}).json()
    thread = first["thread_id"]

    assert asha.get(f"/chat/{thread}").json()["turns"][0]["answer"] == "Private answer."
    for other in (ben, admin):
        assert other.get(f"/chat/{thread}").status_code == 404
        assert other.post("/chat", json={"message": "Go on", "thread_id": thread}).status_code == 404
        assert other.post("/chat/stream", json={"message": "Go on", "thread_id": thread}).status_code == 404
        assert other.put("/feedback", json={"answer_id": first["answer_id"], "rating": "down"}).status_code == 404
    assert len(model.requests) == 1  # refused before any model call

    assert asha.put("/feedback", json={"answer_id": first["answer_id"], "rating": "up"}).status_code == 200
    assert asha.post("/chat", json={"message": "Go on", "thread_id": thread}).status_code == 200


def test_conversations_follow_the_person_across_sign_ins(people, model):  # noqa: F811
    asha, *_ = people
    model.replies = [AIMessage("Mine.")]
    thread = asha.post("/chat", json={"message": "Hi"}).json()["thread_id"]

    asha.post("/logout")
    assert asha.get(f"/chat/{thread}").status_code == 401
    asha.post("/login", json={"email": "asha@example.com", "password": "member-password-1"})
    assert asha.get(f"/chat/{thread}").status_code == 200

def test_older_conversations_without_an_owner(people, model):  # noqa: F811
    asha, _, admin = people
    model.replies = [AIMessage("From before.")]
    workspace_of(admin).agent.invoke(
        {"messages": [{"role": "user", "content": "Old"}]}, {"configurable": {"thread_id": "old"}}
    )
    assert asha.get("/chat/old").status_code == 404
    assert asha.post("/chat", json={"message": "Take over", "thread_id": "old"}).status_code == 404
    assert admin.get("/chat/old").status_code == 200


def test_questions_are_limited_per_person(people, model, monkeypatch):  # noqa: F811
    asha, ben, _ = people
    monkeypatch.setenv("ASSISTANT_QUESTIONS_PER_MINUTE", "2")
    model.replies = [AIMessage("1"), AIMessage("2"), AIMessage("3")]

    assert asha.post("/chat", json={"message": "a"}).status_code == 200
    stream_events(asha, {"message": "b"})
    for path, body in [("/chat", {"message": "c"}), ("/chat/stream", {"message": "c"}), ("/query", {"question": "c"})]:
        response = asha.post(path, json=body)
        assert response.status_code == 429 and "Try again in" in response.json()["detail"]
    # Same address, different person.
    assert ben.post("/chat", json={"message": "a"}).status_code == 200


def test_limiter_forgets_old_events(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: now[0])
    limiter = security.RateLimiter()
    assert [limiter.take("k", 2, 60) for _ in range(3)] == [0, 0, 61]
    now[0] = 61
    assert limiter.take("k", 2, 60) == 0
    now[0] = 200
    assert limiter.wait("k", 2, 60) == 0 and limiter.events == {}


def test_large_bodies_are_refused(client, monkeypatch):
    big = json.dumps({"message": "x" * security.MAX_JSON_BYTES})
    assert client.post("/chat", content=big).status_code == 413

    def chunks():  # no Content-Length
        for _ in range(20):
            yield b"x" * 100_000

    assert client.post("/chat", content=chunks(), headers={"content-type": "application/json"}).status_code == 413

    monkeypatch.setattr(security, "MAX_UPLOAD_BYTES", 1000)
    assert client.post("/ingest", files={"file": ("a.txt", b"x" * 2000)}).status_code == 413
    assert client.get("/documents").json() == []


def test_question_length(client):
    assert client.post("/chat", json={"message": "x" * 8001}).status_code == 422
    assert client.post("/chat", json={"message": "x", "thread_id": "y" * 101}).status_code == 422


def test_uploads_are_refused_before_they_are_read(people):
    def body():
        yield b"x"

    employee = people[0]
    for browser, code in [(TestClient(main.app), 401), (employee, 403)]:
        response = browser.post("/ingest/batch", content=body(), headers={"content-type": "multipart/form-data; boundary=b"})
        # Not 422: the (invalid) form was never parsed.
        assert response.status_code == code


def test_response_headers(client):
    headers = client.get("/health").headers
    policy = headers["content-security-policy"]
    assert "img-src 'self' data:;" in policy and "frame-ancestors 'none'" in policy
    assert headers["x-content-type-options"] == "nosniff" and headers["x-request-id"]
    assert "content-security-policy" not in client.get("/docs").headers


def test_provider_messages_stay_with_admins(client, monkeypatch):
    def failing():
        raise openai.RateLimitError(
            "Limit reached for org_secret123",
            response=httpx2.Response(429, request=httpx2.Request("POST", "https://api.example.com")), body=None,
        )

    monkeypatch.setattr(llm, "get_chat_model", failing)
    response = client.post("/chat", json={"message": "Hi"})
    event = stream_events(client, {"message": "Hi"})[-1]
    for text in (response.json()["detail"], event["detail"]):
        assert "usage limit" in text and "org_secret123" not in text
    assert "org_secret123" in client.get("/admin/queries").json()[0]["error"]


def test_request_log_has_no_ids_or_names(client, caplog):
    with caplog.at_level(logging.INFO, "app.requests"):
        client.get("/documents/salary_list.csv/chunks")
    fields = caplog.records[-1].fields
    assert fields["route"] == "/documents/{source}/chunks" and fields["status"] == 404
    line = security.JsonLines().format(caplog.records[-1])
    assert json.loads(line)["method"] == "GET" and "salary_list" not in line


def test_settings_names(monkeypatch):
    monkeypatch.setenv("POLICY_DESK_PASSWORD", "old")
    assert setting("PASSWORD") == "old"  # earlier .env files keep working
    monkeypatch.setenv("ASSISTANT_PASSWORD", "new")
    assert setting("PASSWORD") == "new"
    monkeypatch.setenv("ASSISTANT_QUESTIONS_PER_MINUTE", "lots")
    with pytest.raises(ValueError, match="whole number"):
        number_setting("QUESTIONS_PER_MINUTE", 20)


def test_names_that_differ_only_in_case_are_one_file(client):
    client.post("/ingest", files={"file": ("Report.txt", b"The first report.")})
    assert client.post("/ingest", files={"file": ("report.TXT", b"Another.")}).status_code == 409
    assert (workspace_of(client).data_dir / "documents" / "Report.txt").read_text() == "The first report."
