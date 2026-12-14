"""Invitations and password resets by email, when an SMTP provider is set."""

import re

import pytest
from conftest import OWNER, join
from fastapi.testclient import TestClient

from app import main
from app.core import auth
from app.services import mailer

SENT = []


class FakeSMTP:
    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        self.user = user

    def send_message(self, message):
        SENT.append(message)


@pytest.fixture
def email_on(monkeypatch):
    SENT.clear()
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(auth.time, "sleep", lambda seconds: None)
    for name, value in [("SMTP_HOST", "smtp.example.com"), ("SMTP_FROM", "Assistant <no-reply@example.com>"),
                        ("SMTP_USER", "apikey"), ("SMTP_PASSWORD", "secret"),
                        ("PUBLIC_URL", "https://assistant.example.com/")]:
        monkeypatch.setenv(f"ASSISTANT_{name}", value)
    return SENT


def link_in(message):
    return re.search(r"https://\S+", message.get_content()).group(0)


def test_off_without_settings(client):
    assert client.get("/me").json()["email_enabled"] is False
    assert TestClient(main.app).post("/forgot", json={"email": OWNER["email"]}).status_code == 404
    assert client.post("/team/invites", json={"role": "member", "email": "new@example.com"}).json()["emailed"] is False


def test_invitations_by_email(client, email_on):
    response = client.post("/team/invites", json={"role": "admin", "email": "New@Example.com"},
                           headers={"host": "evil.example"})
    assert response.json()["emailed"] is True
    [message] = email_on
    assert message["To"] == "new@example.com" and "Northwind" in message["Subject"]
    # The link comes from ASSISTANT_PUBLIC_URL, not the request's Host.
    assert link_in(message) == f"https://assistant.example.com/#/invite/{response.json()['token']}"
    assert client.post("/team/invites", json={"role": "member", "email": "not-an-email"}).status_code == 400


def test_reset_links_by_email(client, email_on):
    member = join(client)
    member_id = member.get("/me").json()["user"]["id"]
    assert client.post(f"/team/users/{member_id}/reset").json()["emailed"] is True
    [message] = email_on
    assert message["To"] == "member@example.com" and "/#/reset/" in link_in(message)


def test_forgot_password(client, email_on):
    stranger = TestClient(main.app)
    known = stranger.post("/forgot", json={"email": OWNER["email"]})
    unknown = stranger.post("/forgot", json={"email": "nobody@example.com"})
    assert known.json() == unknown.json()  # doesn't reveal who has an account
    [message] = email_on
    assert message["To"] == OWNER["email"]

    token = link_in(message).rsplit("/", 1)[1]
    assert stranger.post(f"/reset/{token}", json={"password": "a-fresh-password"}).status_code == 200



def test_forgot_password_is_rate_limited(client, email_on):
    stranger = TestClient(main.app)
    codes = [stranger.post("/forgot", json={"email": OWNER["email"]}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    assert len(email_on) == 5


def test_a_failing_provider_does_not_break_the_invitation(client, email_on, monkeypatch):
    class Down(FakeSMTP):
        def send_message(self, message):
            raise OSError("connection refused")

    monkeypatch.setattr(mailer.smtplib, "SMTP", Down)
    response = client.post("/team/invites", json={"role": "member", "email": "new@example.com"})
    assert response.status_code == 200 and response.json()["emailed"] is False and response.json()["token"]
