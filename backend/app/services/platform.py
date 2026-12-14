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
PLAN_FIELDS = ("status", "plan", "max_users", "max_documents", "max_questions_month")
WORKSPACE_FIELDS = "id, name, accent, retention_days, " + ", ".join(PLAN_FIELDS)
ADMIN_ROLES = ("owner", "admin")
INVITE_DAYS = 7
RESET_HOURS = 24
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


class OverLimit(Exception):
    """The company's plan doesn't allow this (more people, documents or questions)."""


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
                CREATE TABLE IF NOT EXISTS groups (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                    name TEXT NOT NULL,
                    UNIQUE (workspace_id, name));
                CREATE TABLE IF NOT EXISTS group_members (
                    group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    PRIMARY KEY (group_id, user_id));
                -- A document with rows here is readable only by admins and by
                -- members of those groups; without rows, by everyone.
                CREATE TABLE IF NOT EXISTS document_access (
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
                    source TEXT NOT NULL,
                    group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                    PRIMARY KEY (workspace_id, source, group_id));
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS password_resets (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created REAL NOT NULL,
                    expires REAL NOT NULL,
                    used REAL)""")
            # Raised when the password changes, which ends every other session.
            if "session_version" not in {row["name"] for row in db.execute("PRAGMA table_info(users)")}:
                db.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
            # Added after the first release; older files gain the column.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(workspaces)")}
            for column, kind in [
                ("accent", "TEXT"), ("status", "TEXT NOT NULL DEFAULT 'active'"), ("plan", "TEXT"),
                ("max_users", "INTEGER"), ("max_documents", "INTEGER"), ("max_questions_month", "INTEGER"),
                ("retention_days", "INTEGER"),
            ]:
                if column not in columns:
                    db.execute(f"ALTER TABLE workspaces ADD COLUMN {column} {kind}")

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
        return self._one(f"SELECT {WORKSPACE_FIELDS} FROM workspaces WHERE id = ?", workspace_id)

    def workspaces(self) -> list[dict]:
        """Every company, with its number of people, for the operator."""

        return self._all(
            f"SELECT {', '.join('w.' + f for f in WORKSPACE_FIELDS.split(', '))}, w.created, "
            "(SELECT COUNT(*) FROM users u WHERE u.workspace_id = w.id) AS users "
            "FROM workspaces w ORDER BY w.created"
        )

    def delete_workspace(self, workspace_id: str) -> None:
        """Every record of a company: people, invitations, groups, access."""

        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM document_access WHERE workspace_id = ?", (workspace_id,))
            db.execute("DELETE FROM groups WHERE workspace_id = ?", (workspace_id,))
            db.execute("DELETE FROM invites WHERE workspace_id = ?", (workspace_id,))
            db.execute("DELETE FROM users WHERE workspace_id = ?", (workspace_id,))
            db.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))

    def set_retention(self, workspace_id: str, days: int | None) -> None:
        """Delete conversations after this many days; None keeps them."""

        with closing(self._connect()) as db, db:
            db.execute("UPDATE workspaces SET retention_days = ? WHERE id = ?", (days, workspace_id))

    def set_plan(self, workspace_id: str, **changes) -> None:
        """Operator changes: status, plan name and limits (None = no limit)."""

        unknown = set(changes) - set(PLAN_FIELDS)
        if unknown:
            raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}")
        if changes.get("status", "active") not in ("active", "suspended"):
            raise ValueError("Status is active or suspended")
        with closing(self._connect()) as db, db:
            for field, value in changes.items():
                db.execute(f"UPDATE workspaces SET {field} = ? WHERE id = ?", (value, workspace_id))

    def update_workspace(self, workspace_id: str, name: str | None = None, accent: str | None = None) -> None:
        with closing(self._connect()) as db, db:
            if name is not None:
                db.execute("UPDATE workspaces SET name = ? WHERE id = ?", (name, workspace_id))
            if accent is not None:
                # An empty string goes back to the default colour.
                db.execute("UPDATE workspaces SET accent = ? WHERE id = ?", (accent or None, workspace_id))

    def create_workspace(
        self, company: str, name: str, email: str, password: str, limits: dict | None = None
    ) -> dict:
        """A new company with its first person as owner, and optional plan
        limits. Returns that user."""

        email = clean_email(email)
        check_password(password)
        workspace_id, now = secrets.token_hex(8), time.time()
        try:
            with closing(self._connect()) as db, db:
                db.execute("INSERT INTO workspaces (id, name, created) VALUES (?, ?, ?)", (workspace_id, company, now))
                for field, value in (limits or {}).items():
                    if field in PLAN_FIELDS[2:]:
                        db.execute(f"UPDATE workspaces SET {field} = ? WHERE id = ?", (value, workspace_id))
                user_id = self._insert_user(db, workspace_id, email, name, "owner", password)
        except sqlite3.IntegrityError:
            raise Conflict("That email already has an account. Sign in instead.")
        return self.user(user_id)

    def _insert_user(self, db, workspace_id: str, email: str, name: str, role: str, password: str) -> str:
        user_id = secrets.token_hex(8)
        db.execute(
            "INSERT INTO users (id, workspace_id, email, name, role, password_hash, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, workspace_id, email, name, role, hash_password(password), time.time()),
        )
        return user_id

    def user(self, user_id: str) -> dict | None:
        return self._one(
            "SELECT id, workspace_id, email, name, role, created, session_version FROM users WHERE id = ?", user_id
        )

    def authenticate(self, email: str, password: str) -> dict | None:
        row = self._one(
            "SELECT id, password_hash FROM users WHERE email = ?", email.strip().lower()
        )
        if not password_matches(password, row["password_hash"] if row else UNKNOWN) or not row:
            return None
        return self.user(row["id"])

    def check_room_for_people(self, workspace_id: str) -> None:
        limit = self.workspace(workspace_id)["max_users"]
        if limit is not None and len(self.users(workspace_id)) >= limit:
            raise OverLimit(f"Your company's plan allows {limit} people. Ask its owner to change the plan.")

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
            self._set_password(db, user_id, new)

    def _set_password(self, db, user_id: str, password: str) -> None:
        db.execute(
            "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (hash_password(password), user_id),
        )

    # --- Password resets -------------------------------------------------------

    def create_reset(self, user_id: str) -> str:
        """A single-use link token, valid for a day; earlier unused ones stop working."""

        token, now = secrets.token_urlsafe(24), time.time()
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM password_resets WHERE user_id = ? AND used IS NULL", (user_id,))
            db.execute(
                "INSERT INTO password_resets VALUES (?, ?, ?, ?, ?, NULL)",
                (secrets.token_hex(8), token_hash(token), user_id, now, now + RESET_HOURS * 3600),
            )
        return token

    def open_reset(self, token: str) -> dict | None:
        return self._one(
            "SELECT password_resets.id, users.id AS user_id, users.name FROM password_resets "
            "JOIN users ON users.id = password_resets.user_id "
            "WHERE token_hash = ? AND used IS NULL AND expires > ?",
            token_hash(token), time.time(),
        )

    def use_reset(self, token: str, password: str) -> dict:
        check_password(password)
        reset = self.open_reset(token)
        if reset is None:
            raise LookupError("This link has expired or been used. Ask your admin for a new one.")
        with closing(self._connect()) as db, db:
            if db.execute(
                "UPDATE password_resets SET used = ? WHERE id = ? AND used IS NULL", (time.time(), reset["id"])
            ).rowcount != 1:
                raise LookupError("This link has already been used.")
            self._set_password(db, reset["user_id"], password)
        return self.user(reset["user_id"])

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
        self.check_room_for_people(invite["workspace_id"])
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

    # --- Groups and document access -------------------------------------------

    def groups(self, workspace_id: str) -> list[dict]:
        groups = self._all("SELECT id, name FROM groups WHERE workspace_id = ? ORDER BY name", workspace_id)
        members = self._all(
            "SELECT group_id, user_id FROM group_members JOIN groups ON groups.id = group_id "
            "WHERE workspace_id = ?", workspace_id,
        )
        documents = self._all("SELECT group_id, source FROM document_access WHERE workspace_id = ?", workspace_id)
        for group in groups:
            group["members"] = [m["user_id"] for m in members if m["group_id"] == group["id"]]
            group["documents"] = sorted(d["source"] for d in documents if d["group_id"] == group["id"])
        return groups

    def group(self, workspace_id: str, group_id: str) -> dict | None:
        return self._one("SELECT id, name FROM groups WHERE id = ? AND workspace_id = ?", group_id, workspace_id)

    def create_group(self, workspace_id: str, name: str) -> dict:
        group_id = secrets.token_hex(8)
        try:
            with closing(self._connect()) as db, db:
                db.execute("INSERT INTO groups VALUES (?, ?, ?)", (group_id, workspace_id, name))
        except sqlite3.IntegrityError:
            raise Conflict(f"There is already a group called {name}")
        return self.group(workspace_id, group_id)

    def delete_group(self, workspace_id: str, group_id: str) -> None:
        """Refused while a document is limited to this group alone, because
        deleting it would open that document to everyone."""

        only = self._all(
            "SELECT source FROM document_access WHERE workspace_id = ? AND group_id = ? AND source NOT IN "
            "(SELECT source FROM document_access WHERE workspace_id = ? AND group_id != ?)",
            workspace_id, group_id, workspace_id, group_id,
        )
        if only:
            names = ", ".join(row["source"] for row in only[:3]) + (" and others" if len(only) > 3 else "")
            raise Conflict(f"Only this group can read {names}. Change who can read them first.")
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM groups WHERE id = ? AND workspace_id = ?", (group_id, workspace_id))

    def set_group_members(self, workspace_id: str, group_id: str, user_ids: list[str]) -> None:
        people = {user["id"] for user in self.users(workspace_id)}
        if not set(user_ids) <= people:
            raise ValueError("Everyone in a group must belong to this company")
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
            db.executemany("INSERT INTO group_members VALUES (?, ?)", [(group_id, u) for u in set(user_ids)])

    def document_groups(self, workspace_id: str) -> dict[str, list[str]]:
        """Source -> the groups it is limited to, for limited documents only."""

        limited: dict[str, list[str]] = {}
        for row in self._all("SELECT source, group_id FROM document_access WHERE workspace_id = ?", workspace_id):
            limited.setdefault(row["source"], []).append(row["group_id"])
        return limited

    def set_document_groups(self, workspace_id: str, source: str, group_ids: list[str]) -> None:
        """Limit a document to these groups; an empty list opens it to everyone."""

        mine = {group["id"] for group in self._all("SELECT id FROM groups WHERE workspace_id = ?", workspace_id)}
        if not set(group_ids) <= mine:
            raise ValueError("Unknown group")
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM document_access WHERE workspace_id = ? AND source = ?", (workspace_id, source))
            db.executemany(
                "INSERT INTO document_access VALUES (?, ?, ?)", [(workspace_id, source, g) for g in set(group_ids)]
            )

    def hidden_sources(self, workspace_id: str, user_id: str) -> frozenset[str]:
        """Limited documents that none of this person's groups may read."""

        rows = self._all(
            "SELECT DISTINCT source FROM document_access WHERE workspace_id = ? AND source NOT IN ("
            "  SELECT source FROM document_access JOIN group_members USING (group_id)"
            "  WHERE workspace_id = ? AND user_id = ?)",
            workspace_id, workspace_id, user_id,
        )
        return frozenset(row["source"] for row in rows)
