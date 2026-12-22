"""Tables from the documents, in SQLite, queried read-only by the agent.

Totals run over every row in the database engine, never in the model.
"""

import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from app.services.table_extractor import Table

MAX_RESULT_ROWS = 50
QUERY_SECONDS = 5

ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
# A row limit the model put at the end of its query: LIMIT 5, LIMIT 5 OFFSET 10.
ROW_LIMIT = re.compile(r"\blimit\s+\d+(\s*(,|offset)\s*\d+)?[\s;]*$", re.I)
BLOCKED_FUNCTIONS = {"load_extension", "readfile", "writefile", "randomblob", "zeroblob", "fts3_tokenizer"}


# Column names that SQL would misread.
RESERVED = {
    "all", "and", "as", "between", "by", "case", "check", "column", "default", "desc", "else", "end",
    "from", "group", "having", "in", "index", "is", "join", "limit", "not", "null", "on", "or", "order",
    "references", "select", "set", "table", "then", "to", "transaction", "union", "values", "when", "where",
}


def slug(text: str) -> str:
    return re.sub(r"\W+", "_", text.lower(), flags=re.ASCII).strip("_")[:40]


def describe(table: dict) -> str:
    """Where a table comes from, so figures are never attributed to the wrong one."""

    title = f' titled "{table["title"]}"' if table["title"] else ""
    return f"{table['source']}, {table['label']}{title}"


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class TableStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS _tables (name TEXT PRIMARY KEY, source TEXT, label TEXT, "
                "page INTEGER, columns TEXT, row_count INTEGER, notes TEXT, title TEXT)"
            )
            # Documents already looked at, including those without tables.
            db.execute("CREATE TABLE IF NOT EXISTS _sources (source TEXT PRIMARY KEY)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=30)

    def add(self, source: str, tables: list[Table]) -> None:
        """Replace everything stored for one document."""

        with closing(self._connect()) as db, db:
            self._drop(db, source)
            db.execute("INSERT INTO _sources VALUES (?)", (source,))
            taken = {name for (name,) in db.execute("SELECT name FROM _tables")}

            for table in tables:
                stem = slug(Path(source).stem)
                label = slug(table.label)
                base = stem if label == stem else f"{stem}_{label}"
                if not base or not base[0].isalpha():
                    base = f"t_{base}"
                name, n = base, 2
                while name in taken:
                    name, n = f"{base}_{n}", n + 1
                taken.add(name)

                columns: list[dict] = []
                for heading in table.columns:
                    column = slug(heading) or "column"
                    if column in RESERVED:
                        column += "_name"
                    if column[0].isdigit():
                        column = f"c_{column}"
                    base, n = column, 2
                    while column in {c["name"] for c in columns}:
                        column, n = f"{base}_{n}", n + 1
                    columns.append({
                        "name": column, "heading": heading,
                        "type": "number" if heading in table.numeric else "text",
                    })

                definition = ", ".join(
                    f"{quoted(c['name'])} {'REAL' if c['type'] == 'number' else 'TEXT'}" for c in columns
                )
                db.execute(f"CREATE TABLE {quoted(name)} ({definition})")
                db.executemany(
                    f"INSERT INTO {quoted(name)} VALUES ({', '.join('?' * len(columns))})", table.rows
                )
                db.execute("INSERT INTO _tables VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                    name, source, table.label, table.page, json.dumps(columns),
                    len(table.rows), json.dumps(table.notes), table.title,
                ))

    def remove(self, source: str) -> None:
        with closing(self._connect()) as db, db:
            self._drop(db, source)

    def _drop(self, db: sqlite3.Connection, source: str) -> None:
        names = [n for (n,) in db.execute("SELECT name FROM _tables WHERE source = ?", (source,))]
        for name in names:
            db.execute(f"DROP TABLE IF EXISTS {quoted(name)}")
        db.execute("DELETE FROM _tables WHERE source = ?", (source,))
        db.execute("DELETE FROM _sources WHERE source = ?", (source,))

    def sources(self) -> set[str]:
        with closing(self._connect()) as db:
            return {source for (source,) in db.execute("SELECT source FROM _sources")}

    def tables(self) -> list[dict]:
        with closing(self._connect()) as db:
            db.row_factory = sqlite3.Row
            return [
                {**dict(row), "columns": json.loads(row["columns"]), "notes": json.loads(row["notes"])}
                for row in db.execute("SELECT * FROM _tables ORDER BY name")
            ]

    def get(self, name: str) -> dict:
        for table in self.tables():
            if table["name"] == name:
                return table
        raise ValueError(f"No table named {name!r}. Use list_tables.")

    def rows(self, name: str) -> list[dict]:
        self.get(name)
        with closing(self._connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(f"SELECT * FROM {quoted(name)}")]

    def query(self, sql: str, hidden: frozenset[str] | set[str] = frozenset()) -> dict:
        """Run one SELECT. {"columns", "rows", "truncated", "matched", "tables"}.

        `matched` is how many rows the query finds without its own LIMIT or
        ours (None if counting them failed), so a partial result can say so.

        Tables named in `hidden` (from documents the person may not read), the
        list of tables and SQLite's own schema can't be read.

        The SQL comes from a model reading user documents, so the database
        itself refuses anything but reading: a read-only connection, an
        authorizer that allows SELECT only, a time limit and a size limit.
        """

        used: set[str] = set()

        def authorize(action, first, second, *_):
            if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in BLOCKED_FUNCTIONS:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and first:
                if first in hidden or first.startswith(("_", "sqlite_")):
                    return sqlite3.SQLITE_DENY
                used.add(first)
            return sqlite3.SQLITE_OK if action in ALLOWED_ACTIONS else sqlite3.SQLITE_DENY

        deadline = time.monotonic() + QUERY_SECONDS
        uri = f"{self.path.resolve().as_uri()}?mode=ro"

        with closing(sqlite3.connect(uri, uri=True, timeout=30)) as db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
            db.set_authorizer(authorize)
            db.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
            try:
                cursor = db.execute(sql)
                if cursor.description is None:
                    raise ValueError("Only a single SELECT is allowed.")
                rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
                columns = [column[0] for column in cursor.description]
            except (sqlite3.Error, sqlite3.Warning) as error:
                message = str(error)
                if "interrupted" in message:
                    message = "the query took too long"
                if "prohibited" in message or "not authorized" in message:
                    message = "only SELECT on the listed tables is allowed"
                raise ValueError(f"Query failed: {message}")

            matched, limit = len(rows), ROW_LIMIT.search(sql)
            if rows and (limit or matched > MAX_RESULT_ROWS):
                whole = sql[:limit.start()] if limit else sql.rstrip().rstrip(";")
                try:
                    # On lines of their own, so a trailing -- comment can't hide the bracket.
                    matched = db.execute(f"SELECT COUNT(*) FROM (\n{whole}\n)").fetchone()[0]
                except (sqlite3.Error, sqlite3.Warning):
                    matched = None

        return {
            "columns": columns,
            "rows": [
                [round(v, 6) if isinstance(v, float) else v for v in row]
                for row in rows[:MAX_RESULT_ROWS]
            ],
            "truncated": len(rows) > MAX_RESULT_ROWS,
            "matched": matched,
            "tables": sorted(used & {table["name"] for table in self.tables()}),
        }
