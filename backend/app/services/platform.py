"""Companies (workspaces), their people and invitations, in one SQLite file.

Everything a company uploads or asks lives in its own workspace folder (see
workspace.py); this file only knows who belongs where.
"""

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

ROLES = ("owner", "admin", "member")
ADMIN_ROLES = ("owner", "admin")
INVITE_DAYS = 7
MIN_PASSWORD = 10
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# scrypt with these settings takes about 50 ms and 16 MB per check, which
# makes guessing stolen hashes slow.
SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def password_matches(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **SCRYPT)
    return hmac.compare_digest(candidate.hex(), digest)


# Checked against when the email is unknown, so a wrong email takes as long
# as a wrong password and doesn't reveal who has an account.
UNKNOWN = hash_password(secrets.token_hex(16))


def clean_email(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise ValueError("Enter a valid email address")
    return email


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters")


def token_hash(token: str) -> str:
    # Only the hash is stored, so a copy of the database can't be used to
    # accept invitations.
    return hashlib.sha256(token.encode()).hexdigest()


class Conflict(ValueError):
    """The request clashes with what exists, e.g. an email already in use."""


class Platform:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member')),
                    password_hash TEXT NOT NULL,
                    created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS invites (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                    role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
                    created_by TEXT NOT NULL,
                    created REAL NOT NULL,
                    expires REAL NOT NULL,
                    accepted_by TEXT);
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def _one(self, sql: str, *values) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute(sql, values).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, *values) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(sql, values)]

    # --- Companies and people ----------------------------------------------

    def has_workspaces(self) -> bool:
        return self._one("SELECT 1 AS found FROM workspaces LIMIT 1") is not None

    def workspace(self, workspace_id: str) -> dict | None:
        return self._one("SELECT id, name FROM workspaces WHERE id = ?", workspace_id)

    def create_workspace(self, company: str, name: str, email: str, password: str) -> dict:
        """A new company with its first person as owner. Returns that user."""

        email = clean_email(email)
        check_password(password)
        workspace_id, now = secrets.token_hex(8), time.time()
        try:
            with closing(self._connect()) as db, db:
                db.execute("INSERT INTO workspaces VALUES (?, ?, ?)", (workspace_id, company, now))
                user_id = self._insert_user(db, workspace_id, email, name, "owner", password)
        except sqlite3.IntegrityError:
            raise Conflict("That email already has an account. Sign in instead.")
        return self.user(user_id)

    def _insert_user(self, db, workspace_id: str, email: str, name: str, role: str, password: str) -> str:
        user_id = secrets.token_hex(8)
        db.execute(
            "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, workspace_id, email, name, role, hash_password(password), time.time()),
        )
        return user_id

    def user(self, user_id: str) -> dict | None:
        return self._one(
            "SELECT id, workspace_id, email, name, role, created FROM users WHERE id = ?", user_id
        )

    def authenticate(self, email: str, password: str) -> dict | None:
        row = self._one(
            "SELECT id, password_hash FROM users WHERE email = ?", email.strip().lower()
        )
        if not password_matches(password, row["password_hash"] if row else UNKNOWN) or not row:
            return None
        return self.user(row["id"])

    def users(self, workspace_id: str) -> list[dict]:
        return self._all(
            "SELECT id, email, name, role, created FROM users WHERE workspace_id = ? ORDER BY created",
            workspace_id,
        )

    def owners(self, workspace_id: str) -> int:
        return self._one(
            "SELECT COUNT(*) AS n FROM users WHERE workspace_id = ? AND role = 'owner'", workspace_id
        )["n"]

    def set_role(self, user_id: str, role: str) -> None:
        if role not in ROLES:
            raise ValueError("Unknown role")
        with closing(self._connect()) as db, db:
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))

    def remove_user(self, user_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def change_password(self, user_id: str, current: str, new: str) -> None:
        row = self._one("SELECT password_hash FROM users WHERE id = ?", user_id)
        if not row or not password_matches(current, row["password_hash"]):
            raise ValueError("Your current password isn't right")
        check_password(new)
        with closing(self._connect()) as db, db:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user_id))

    # --- Invitations ---------------------------------------------------------

    def invite(self, workspace_id: str, role: str, created_by: str) -> tuple[dict, str]:
        """A single-use invitation. Returns it and its secret token, which is
        shown once and never stored."""

        if role not in ("admin", "member"):
            raise ValueError("Invite people as an admin or a member")
        token, invite_id, now = secrets.token_urlsafe(24), secrets.token_hex(8), time.time()
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO invites VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (invite_id, token_hash(token), workspace_id, role, created_by, now, now + INVITE_DAYS * 86400),
            )
        return self._one("SELECT id, role, created, expires FROM invites WHERE id = ?", invite_id), token

    def invites(self, workspace_id: str) -> list[dict]:
        """Invitations not yet accepted or expired."""

        return self._all(
            "SELECT id, role, created, expires FROM invites "
            "WHERE workspace_id = ? AND accepted_by IS NULL AND expires > ? ORDER BY created",
            workspace_id, time.time(),
        )

    def revoke_invite(self, workspace_id: str, invite_id: str) -> bool:
        with closing(self._connect()) as db, db:
            return db.execute(
                "DELETE FROM invites WHERE id = ? AND workspace_id = ? AND accepted_by IS NULL",
                (invite_id, workspace_id),
            ).rowcount > 0

    def open_invite(self, token: str) -> dict | None:
        """The usable invitation for this token, with the company's name."""

        return self._one(
            "SELECT invites.id, invites.role, invites.workspace_id, workspaces.name AS workspace "
            "FROM invites JOIN workspaces ON workspaces.id = invites.workspace_id "
            "WHERE token_hash = ? AND accepted_by IS NULL AND expires > ?",
            token_hash(token), time.time(),
        )

    def accept_invite(self, token: str, name: str, email: str, password: str) -> dict:
        email = clean_email(email)
        check_password(password)
        invite = self.open_invite(token)
        if invite is None:
            raise LookupError("This invitation has expired or been used. Ask for a new one.")
        try:
            with closing(self._connect()) as db, db:
                user_id = self._insert_user(db, invite["workspace_id"], email, name, invite["role"], password)
                # In the same transaction, and only if still unused: two
                # people can't accept one invitation.
                if db.execute(
                    "UPDATE invites SET accepted_by = ? WHERE id = ? AND accepted_by IS NULL",
                    (user_id, invite["id"]),
                ).rowcount != 1:
                    raise LookupError("This invitation has already been used.")
        except sqlite3.IntegrityError:
            raise Conflict("That email already has an account. Sign in instead.")
        return self.user(user_id)
