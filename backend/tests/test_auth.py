"""Accounts, roles, invitations, and keeping companies apart."""

import time

import pytest
from conftest import OWNER, join, restarted_app, workspace_of
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from test_agent import model  # noqa: F401

from app import main
from app.core import auth, security
from app.services import platform


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(auth.time, "sleep", lambda seconds: None)


def upload(client, name, text):
    return client.post("/ingest", files={"file": (name, text.encode())})


def other_company(monkeypatch):
    """A second company, signed up in its own browser."""
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    browser = TestClient(main.app)
    response = browser.post("/signup", json={
        "company": "Globex", "name": "Gina Globex", "email": "gina@globex.example", "password": "globex-password",
    })
    assert response.status_code == 200, response.text
    return browser


def test_signed_out_requests_are_rejected(client):
    stranger = TestClient(main.app)
    assert stranger.get("/me").json()["user"] is None

    for method, path in [("get", "/documents"), ("get", "/chat/x"), ("get", "/stats"), ("get", "/team"),
                         ("get", "/documents/a.txt/chunks"), ("delete", "/documents/a.txt")]:
        assert getattr(stranger, method)(path).status_code == 401
    assert stranger.post("/chat", json={"message": "Hi"}).status_code == 401
    assert stranger.post("/query", json={"question": "Hi"}).status_code == 401
    assert upload(stranger, "a.txt", "x").status_code == 401


def test_first_sign_up_then_invitation_only(client, monkeypatch):
    me = client.get("/me").json()
    assert me["user"]["role"] == "owner" and me["workspace"]["name"] == "Northwind"
    assert me["signup_open"] is False

    response = TestClient(main.app).post("/signup", json={**OWNER, "email": "new@example.com"})
    assert response.status_code == 403
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    assert TestClient(main.app).get("/me").json()["signup_open"] is True


def test_sign_in_and_out(client):
    client.post("/logout")
    assert client.get("/documents").status_code == 401

    wrong = client.post("/login", json={"email": OWNER["email"], "password": "not-it-at-all"})
    unknown = client.post("/login", json={"email": "nobody@example.com", "password": "not-it-at-all"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # doesn't reveal who has an account

    signed_in = client.post("/login", json={"email": "OWNER@example.com ", "password": OWNER["password"]})
    assert signed_in.json()["user"]["email"] == OWNER["email"]
    assert client.get("/documents").status_code == 200


def test_passwords_are_stored_as_slow_salted_hashes(client):
    stored = main.app.state.platform._one("SELECT password_hash FROM users")["password_hash"]
    assert OWNER["password"] not in stored and stored.startswith("scrypt$")
    assert platform.hash_password("same") != platform.hash_password("same")


def test_bad_sign_ups_are_refused(client, monkeypatch):
    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    browser = TestClient(main.app)
    for change, code in [({"email": "not-an-email"}, 400), ({"password": "short"}, 400),
                         ({"email": OWNER["email"]}, 409), ({"company": ""}, 422)]:
        assert browser.post("/signup", json={**OWNER, "email": "x@example.com", **change}).status_code == code


def test_password_guessing_is_stopped(client):
    guesser = TestClient(main.app)
    codes = [
        guesser.post("/login", json={"email": OWNER["email"], "password": f"guess-{n}"}).status_code
        for n in range(security.LOGIN_FAILURES + 1)
    ]
    assert codes == [401] * security.LOGIN_FAILURES + [429]
    blocked = guesser.post("/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    # People already signed in carry on.
    assert client.get("/documents").status_code == 200


def test_invitations(client):
    member = join(client)
    assert member.get("/me").json()["user"]["role"] == "member"
    assert member.get("/me").json()["workspace"]["name"] == "Northwind"

    # Single use, and only admins can invite.
    token = client.post("/team/invites", json={"role": "admin"}).json()["token"]
    assert TestClient(main.app).get(f"/invites/{token}").json() == {"workspace": "Northwind", "role": "admin"}
    accept = {"name": "A", "email": "a@example.com", "password": "a-password-123"}
    assert TestClient(main.app).post(f"/invites/{token}/accept", json=accept).status_code == 200
    again = TestClient(main.app).post(f"/invites/{token}/accept", json={**accept, "email": "b@example.com"})
    assert again.status_code == 404
    assert member.post("/team/invites", json={"role": "member"}).status_code == 403
    assert TestClient(main.app).get("/invites/made-up-token").status_code == 404

    # Pending invitations can be withdrawn; the token itself is never listed.
    pending = client.post("/team/invites", json={"role": "member"}).json()
    listed = client.get("/team").json()
    assert [i["id"] for i in listed["invites"]] == [pending["id"]] and "token" not in listed["invites"][0]
    assert client.delete(f"/team/invites/{pending['id']}").status_code == 200
    assert TestClient(main.app).get(f"/invites/{pending['token']}").status_code == 404


def test_expired_invitations_are_refused(client, monkeypatch):
    token = client.post("/team/invites", json={"role": "member"}).json()["token"]
    later = time.time() + platform.INVITE_DAYS * 86400 + 1
    monkeypatch.setattr(platform.time, "time", lambda: later)
    assert TestClient(main.app).get(f"/invites/{token}").status_code == 404


def test_members_can_read_but_not_change_documents(client):
    upload(client, "policy.txt", "Leave is 22 days.")
    member = join(client)

    assert [d["source"] for d in member.get("/documents").json()] == ["policy.txt"]
    assert upload(member, "mine.txt", "x").status_code == 403
    assert member.delete("/documents/policy.txt").status_code == 403
    assert member.get("/team").status_code == 403


def test_roles_and_removal(client):
    member = join(client)
    member_id = member.get("/me").json()["user"]["id"]
    admin = join(client, role="admin", email="admin@example.com")
    owner_id = client.get("/me").json()["user"]["id"]

    # Admins manage members, but only owners touch owners.
    assert admin.patch(f"/team/users/{member_id}", json={"role": "admin"}).json()["role"] == "admin"
    assert admin.patch(f"/team/users/{member_id}", json={"role": "owner"}).status_code == 403
    assert admin.delete(f"/team/users/{owner_id}").status_code == 403

    # A company always keeps an owner.
    assert client.patch(f"/team/users/{owner_id}", json={"role": "admin"}).status_code == 400
    assert client.delete(f"/team/users/{owner_id}").status_code == 400

    # Removal and role changes apply at once, to sessions already open.
    assert client.patch(f"/team/users/{member_id}", json={"role": "member"}).status_code == 200
    assert member.post("/team/invites", json={"role": "member"}).status_code == 403
    assert client.delete(f"/team/users/{member_id}").status_code == 200
    assert member.get("/documents").status_code == 401


def test_change_password(client):
    assert client.post("/account/password", json={"current": "wrong-one!!", "new": "brand-new-pass"}).status_code == 400
    assert client.post("/account/password", json={"current": OWNER["password"], "new": "short"}).status_code == 400
    assert client.post("/account/password", json={"current": OWNER["password"], "new": "brand-new-pass"}).status_code == 200
    client.post("/logout")
    assert client.post("/login", json={"email": OWNER["email"], "password": "brand-new-pass"}).status_code == 200


def test_companies_never_see_each_other(client, model, monkeypatch):  # noqa: F811
    upload(client, "northwind_salaries.txt", "Northwind secret: the CEO earns 9,99,999.")
    client.post("/ingest", files={"file": ("payroll.csv", b"Name,Pay\nAsha,100\nBen,200\n")})
    model.replies = [AIMessage("Private Northwind answer.")]
    thread = client.post("/chat", json={"message": "Northwind question"}).json()
    northwind_user = client.get("/me").json()["user"]["id"]

    globex = other_company(monkeypatch)
    assert globex.get("/documents").json() == []
    assert globex.get("/documents/northwind_salaries.txt/chunks").status_code == 404
    assert globex.delete("/documents/northwind_salaries.txt").status_code == 404
    assert globex.get(f"/chat/{thread['thread_id']}").status_code == 404
    # The same conversation id in another company is a new, empty conversation:
    # the model sees nothing of Northwind's.
    model.replies = [AIMessage("Globex answer.")]
    assert globex.post("/chat", json={"message": "Go on", "thread_id": thread["thread_id"]}).status_code == 200
    assert [m.type for m in model.requests[-1]] == ["system", "human"]
    assert "Northwind" not in str(model.requests[-1])
    assert globex.put("/feedback", json={"answer_id": thread["answer_id"], "rating": "down"}).status_code == 404
    assert [q["question"] for q in globex.get("/admin/queries").json()] == ["Go on"]
    assert globex.get("/admin/uploads").json() == []
    assert globex.get("/stats").json()["documents"] == 0
    assert globex.patch(f"/team/users/{northwind_user}", json={"role": "member"}).status_code == 404
    assert globex.delete(f"/team/users/{northwind_user}").status_code == 404
    assert [u["email"] for u in globex.get("/team").json()["users"]] == ["gina@globex.example"]

    # Search, tables and the agent's tools only see the company's own data.
    found = globex.post("/query", json={"question": "CEO salary Northwind secret"}).json()
    assert found["sources"] == []
    tools = workspace_of(globex)
    assert tools.tables.tables() == [] and tools.store.documents == []

    # Same file name in both companies: two separate documents.
    assert upload(globex, "northwind_salaries.txt", "Globex's own file.").status_code == 200
    assert [c["text"] for c in globex.get("/documents/northwind_salaries.txt/chunks").json()] == ["Globex's own file."]
    assert "CEO" in client.get("/documents/northwind_salaries.txt/chunks").json()[0]["text"]


def test_existing_single_company_data_becomes_the_first_workspace(tmp_path, monkeypatch, embedding_service, docs_dir):
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "old.txt").write_text("kept", encoding="utf-8")
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "EmbeddingService", lambda: embedding_service)

    with TestClient(main.app) as client:
        assert client.post("/signup", json=OWNER).status_code == 200
        folder = workspace_of(client).data_dir
    assert (folder / "documents" / "old.txt").read_text(encoding="utf-8") == "kept"
    assert (tmp_path / "documents" / "old.txt").exists()  # copied, not moved

    with restarted_app():
        pass  # signs in again after a restart


def test_password_reset_links(client):
    member = join(client)
    member_id = member.get("/me").json()["user"]["id"]
    link = client.post(f"/team/users/{member_id}/reset").json()
    token = link["path"].rsplit("/", 1)[1]

    stranger = TestClient(main.app)
    assert stranger.get(f"/reset/{token}").json() == {"name": "Max Member"}
    assert stranger.post(f"/reset/{token}", json={"password": "short"}).status_code == 400
    assert stranger.post(f"/reset/{token}", json={"password": "a-brand-new-one"}).json()["user"]["id"] == member_id

    # Single use; the old password no longer works; old sessions end.
    assert stranger.post(f"/reset/{token}", json={"password": "another-new-one"}).status_code == 404
    assert member.get("/documents").status_code == 401
    assert member.post("/login", json={"email": "member@example.com", "password": "member-password-1"}).status_code == 401
    assert member.post("/login", json={"email": "member@example.com", "password": "a-brand-new-one"}).status_code == 200

    # A newer link replaces an unused older one.
    first = client.post(f"/team/users/{member_id}/reset").json()["path"].rsplit("/", 1)[1]
    client.post(f"/team/users/{member_id}/reset")
    assert TestClient(main.app).get(f"/reset/{first}").status_code == 404


def test_who_can_create_reset_links(client):
    member = join(client)
    admin = join(client, role="admin", email="admin@example.com")
    owner_id = client.get("/me").json()["user"]["id"]
    member_id = member.get("/me").json()["user"]["id"]

    assert member.post(f"/team/users/{owner_id}/reset").status_code == 403
    assert admin.post(f"/team/users/{owner_id}/reset").status_code == 403
    assert admin.post(f"/team/users/{member_id}/reset").status_code == 200
    assert client.post(f"/team/users/{owner_id}/reset").status_code == 400  # your own: use Settings
    assert client.post("/team/users/nobody/reset").status_code == 404


def test_reset_links_expire(client, monkeypatch):
    member = join(client)
    token = client.post(f"/team/users/{member.get('/me').json()['user']['id']}/reset").json()["path"].rsplit("/", 1)[1]
    later = time.time() + platform.RESET_HOURS * 3600 + 1
    monkeypatch.setattr(platform.time, "time", lambda: later)
    assert TestClient(main.app).get(f"/reset/{token}").status_code == 404


def test_changing_your_password_signs_out_other_sessions(client):
    elsewhere = TestClient(main.app)
    elsewhere.post("/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    assert client.post("/account/password", json={"current": OWNER["password"], "new": "brand-new-pass"}).status_code == 200
    assert client.get("/documents").status_code == 200
    assert elsewhere.get("/documents").status_code == 401


def test_changes_are_recorded_for_admins(client, monkeypatch):
    member = join(client)
    member_id = member.get("/me").json()["user"]["id"]
    hr = client.post("/groups", json={"name": "HR"}).json()
    client.put(f"/groups/{hr['id']}/members", json={"user_ids": [member_id]})
    client.post("/ingest", files={"file": ("pay.txt", b"Pay.")}, data={"group_ids": [hr["id"]]})
    client.put("/documents/pay.txt/access", json={"group_ids": []})
    client.patch(f"/team/users/{member_id}", json={"role": "admin"})
    client.delete("/documents/pay.txt")
    monkeypatch.setenv("ASSISTANT_OPERATOR_EMAILS", OWNER["email"])
    client.patch(f"/operator/workspaces/{client.get('/me').json()['workspace']['id']}", json={"max_users": 9})

    actions = [c["action"] for c in reversed(client.get("/admin/changes").json())]
    assert actions == [
        "Created the company account Northwind",
        "Created an invitation to join as a member",
        "Joined as a member",
        "Created the group HR",
        "Set the members of HR: member@example.com",
        "Uploaded pay.txt, limited to HR",
        "Opened pay.txt to everyone",
        "Changed member@example.com from member to admin",
        "Removed pay.txt",
        "Changed the plan: max users 9",
    ]
    actors = {c["actor"] for c in client.get("/admin/changes").json()}
    assert actors == {OWNER["email"], "member@example.com", f"{OWNER['email']} (service provider)"}
    assert join(client, email="m2@example.com").get("/admin/changes").status_code == 403
