import pytest
from conftest import join, workspace_of
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app import main
from app.services.activity import answer_status
from test_agent import calls, model, stream_events, upload_it_policy  # noqa: F401


def test_questions_are_logged_rated_and_counted(client, model, docs_dir):  # noqa: F811
    upload_it_policy(client, docs_dir)
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    model.replies = [
        AIMessage("", tool_calls=calls(("list_documents", {})).tool_calls, usage_metadata=usage),
        AIMessage("Hello.", usage_metadata=usage),
        AIMessage("I couldn’t find that in the documents."),
    ]
    first = client.post("/chat", json={"message": "Hi"}).json()
    stream_events(client, {"message": "Unknown?", "thread_id": first["thread_id"]})

    rating = {"answer_id": first["answer_id"], "rating": "down", "comment": "Too short"}
    assert client.put("/feedback", json=rating).status_code == 200
    assert client.put("/feedback", json={**rating, "answer_id": "nope"}).status_code == 404
    assert client.put("/feedback", json={**rating, "rating": "meh"}).status_code == 422

    stats = client.get("/stats").json()
    assert (stats["questions"], stats["documents"]) == (2, 1)
    assert stats["statuses"]["answered"] == 1 and stats["statuses"]["not_found"] == 1
    assert stats["total_tokens"] == 240 and stats["tokens_per_question"] == 240  # unreported isn't zero
    assert stats["per_day"][-1]["questions"] == 2 and len(stats["per_day"]) == 14
    assert stats["feedback"] == {"up": 0, "down": 1} and stats["tools"] == {"list_documents": 1}

    newest, oldest = client.get("/admin/queries").json()
    assert oldest["comment"] == "Too short" and newest["question"] == "Unknown?"
    turns = client.get(f"/chat/{first['thread_id']}").json()["turns"]
    assert [(t["rating"], t["rateable"]) for t in turns] == [("down", True), (None, True)]

    client.put("/feedback", json={"answer_id": first["answer_id"], "rating": None})
    assert client.get("/stats").json()["feedback"]["down"] == 0


def test_failures_are_logged(client, model, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "bad.exe"
    path.write_bytes(b"x")
    with path.open("rb") as file:
        client.post("/ingest", files={"file": ("bad.exe", file)})
    [upload] = client.get("/admin/uploads").json()
    assert upload["status"] == "failed" and "Supported types" in upload["error"]

    def boom(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(workspace_of(client).agent, "stream", boom)
    [event] = stream_events(client, {"message": "Hi"})
    assert event["type"] == "error" and "secret" not in event["detail"]
    assert client.get("/stats").json()["statuses"]["error"] == 1
    assert client.get("/stats").json()["median_seconds"] is None


def test_members_see_totals_but_not_questions(client, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-secret")
    for path in ["/stats", "/settings", "/admin/queries", "/admin/uploads"]:
        assert TestClient(main.app).get(path).status_code == 401

    member = join(client)
    assert member.get("/stats").status_code == 200
    assert member.get("/admin/queries").status_code == 403
    assert member.get("/admin/uploads").status_code == 403
    settings = member.get("/settings")
    assert settings.json()["role"] == "member" and settings.json()["workspace"] == "Northwind"
    assert "secret" not in settings.text and "password" not in settings.text


@pytest.mark.parametrize("answer, citations, gave_up, status", [
    ("I could not find this in the documents.", 0, False, "not_found"),
    ("Part is covered. I could not find the rest.", 1, False, "answered"),
    ("You get 22 days.", 1, False, "answered"), ("x", 0, True, "gave_up"),
])
def test_answer_status(answer, citations, gave_up, status):
    assert answer_status(answer, citations, gave_up) == status
