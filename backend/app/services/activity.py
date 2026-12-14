"""What actually happened: uploads, questions and answer feedback, in SQLite.

The dashboard and admin pages are built only from these rows.
"""

import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from statistics import median

SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY, at REAL, source TEXT, role TEXT, size_bytes INTEGER,
    status TEXT, chunks INTEGER, tables INTEGER, error TEXT, seconds REAL
);
CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY, at REAL, thread_id TEXT, answer_id TEXT UNIQUE, question TEXT,
    role TEXT, model TEXT, status TEXT, seconds REAL, input_tokens INTEGER,
    output_tokens INTEGER, tools TEXT, citations INTEGER, error TEXT
);
CREATE INDEX IF NOT EXISTS queries_at ON queries (at);
CREATE TABLE IF NOT EXISTS conversations (
    thread_id TEXT PRIMARY KEY, owner TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS feedback (
    answer_id TEXT PRIMARY KEY, at REAL, rating TEXT, comment TEXT
);
-- Who changed what: people, access, documents, branding, plan.
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY, at REAL, actor TEXT, action TEXT
);
"""

DECLINED = re.compile(
    r"(could ?n[o']t|could not|can ?not|can't|unable to|did ?n[o']t|did not) (find|locate)|"
    r"(not|isn't|aren't) (found|mentioned|available|covered|specified) in the documents",
    re.I,
)


def answer_status(answer: str, citations: int, gave_up: bool) -> str:
    """'answered', 'not_found' (says the documents don't have it) or 'gave_up'.

    ponytail: wording match on answers without sources; ask the model for a
    structured flag if the rate needs to be exact.
    """

    if gave_up:
        return "gave_up"
    # Models use typographic apostrophes.
    if not citations and DECLINED.search(answer.replace("’", "'")):
        return "not_found"
    return "answered"


class ActivityLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def _all(self, sql: str, *values) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(sql, values)]

    def _insert(self, table: str, **values) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                tuple(values.values()),
            )

    def usage_since(self, since: float) -> dict:
        """Questions asked and tokens used since a time, for plans and billing."""

        row = self._all(
            "SELECT COUNT(*) AS questions, SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS tokens, "
            "MAX(at) AS last FROM queries WHERE at >= ?", since,
        )[0]
        return {"questions": row["questions"], "tokens": row["tokens"] or 0, "last_question": row["last"]}

    def stale_threads(self, before: float) -> list[str]:
        """Conversations whose last question (or start) is older than `before`."""

        return [row["thread_id"] for row in self._all(
            "SELECT thread_id FROM conversations c WHERE COALESCE("
            "(SELECT MAX(at) FROM queries q WHERE q.thread_id = c.thread_id), c.at) < ?", before,
        )]

    def forget(self, thread_ids: list[str], before: float) -> None:
        """Remove these conversations, and questions and ratings older than `before`."""

        with closing(self._connect()) as db, db:
            db.executemany("DELETE FROM conversations WHERE thread_id = ?", [(t,) for t in thread_ids])
            db.execute("DELETE FROM feedback WHERE answer_id IN (SELECT answer_id FROM queries WHERE at < ?)", (before,))
            db.execute("DELETE FROM queries WHERE at < ?", (before,))

    def change(self, actor: str, action: str) -> None:
        self._insert("changes", at=time.time(), actor=actor, action=action)

    def changes(self, limit: int = 200) -> list[dict]:
        return self._all("SELECT at, actor, action FROM changes ORDER BY id DESC LIMIT ?", limit)

    def upload(self, **values) -> None:
        self._insert("uploads", at=time.time(), **values)

    def query(self, *, tools: list[str], **values) -> None:
        self._insert("queries", at=time.time(), tools=json.dumps(tools), **values)

    def claim(self, thread_id: str, owner: str) -> str:
        """Make a conversation this owner's unless it has one; returns its owner."""

        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO conversations VALUES (?, ?, ?)", (thread_id, owner, time.time()))
        return self.owner(thread_id)

    def owner(self, thread_id: str) -> str | None:
        rows = self._all("SELECT owner FROM conversations WHERE thread_id = ?", thread_id)
        return rows[0]["owner"] if rows else None

    def thread_of(self, answer_id: str) -> str | None:
        rows = self._all("SELECT thread_id FROM queries WHERE answer_id = ?", answer_id)
        return rows[0]["thread_id"] if rows else None

    def rate(self, answer_id: str, rating: str | None, comment: str | None) -> bool:
        """Save, change or (rating None) withdraw feedback. False if that
        answer was never logged."""

        with closing(self._connect()) as db, db:
            if not db.execute("SELECT 1 FROM queries WHERE answer_id = ?", (answer_id,)).fetchone():
                return False
            if rating is None:
                db.execute("DELETE FROM feedback WHERE answer_id = ?", (answer_id,))
            else:
                db.execute(
                    "INSERT INTO feedback VALUES (?, ?, ?, ?) ON CONFLICT (answer_id) DO UPDATE "
                    "SET at = excluded.at, rating = excluded.rating, comment = excluded.comment",
                    (answer_id, time.time(), rating, comment),
                )
            return True

    def ratings(self, thread_id: str) -> dict[str, str | None]:
        """answer id -> rating (None if unrated) for a conversation's logged answers."""

        rows = self._all(
            "SELECT q.answer_id, f.rating FROM queries q LEFT JOIN feedback f USING (answer_id) "
            "WHERE q.thread_id = ? AND q.answer_id IS NOT NULL", thread_id,
        )
        return {row["answer_id"]: row["rating"] for row in rows}

    def recent_queries(self, limit: int = 100) -> list[dict]:
        rows = self._all(
            "SELECT q.*, f.rating, f.comment FROM queries q LEFT JOIN feedback f USING (answer_id) "
            "ORDER BY q.id DESC LIMIT ?", limit,
        )
        return [{**row, "tools": json.loads(row["tools"])} for row in rows]

    def recent_uploads(self, limit: int = 100) -> list[dict]:
        return self._all("SELECT * FROM uploads ORDER BY id DESC LIMIT ?", limit)

    def stats(self, days: int) -> dict:
        """Totals for the last `days` days, today included, in server-local days."""

        now = time.localtime()
        midnight = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
        # Noon avoids slipping a day when the clocks change.
        dates = [
            time.strftime("%Y-%m-%d", time.localtime(midnight + 43200 - 86400 * back))
            for back in range(days - 1, -1, -1)
        ]
        rows = [
            row for row in self._all("SELECT * FROM queries WHERE at >= ?", midnight - 86400 * days)
            if time.strftime("%Y-%m-%d", time.localtime(row["at"])) >= dates[0]
        ]
        feedback = self._all("SELECT rating, COUNT(*) AS n FROM feedback WHERE at >= ? GROUP BY rating",
                             midnight - 86400 * (days - 1))

        per_day = dict.fromkeys(dates, 0)
        statuses = {"answered": 0, "not_found": 0, "gave_up": 0, "error": 0, "stopped": 0}
        tools: dict[str, int] = {}
        for row in rows:
            per_day[time.strftime("%Y-%m-%d", time.localtime(row["at"]))] += 1
            statuses[row["status"]] += 1
            for name in json.loads(row["tools"]):
                tools[name] = tools.get(name, 0) + 1

        done = [r for r in rows if r["status"] not in ("error", "stopped")]
        seconds = sorted(r["seconds"] for r in done)
        metered = [r["input_tokens"] + r["output_tokens"] for r in done if r["input_tokens"] is not None]

        return {
            "days": days,
            "questions": len(rows),
            "per_day": [{"date": day, "questions": n} for day, n in per_day.items()],
            "statuses": statuses,
            "median_seconds": round(median(seconds), 1) if seconds else None,
            # Nearest rank: the slowest 1 in 20.
            "p95_seconds": round(seconds[max(0, -(-len(seconds) * 95 // 100) - 1)], 1) if seconds else None,
            "total_tokens": sum(metered) if metered else None,
            "tokens_per_question": round(sum(metered) / len(metered)) if metered else None,
            "tools": dict(sorted(tools.items(), key=lambda item: -item[1])),
            "feedback": {"up": 0, "down": 0, **{f["rating"]: f["n"] for f in feedback}},
        }
