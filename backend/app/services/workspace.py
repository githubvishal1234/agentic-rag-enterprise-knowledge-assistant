"""One company's data, kept in its own folder.

Each workspace has its own documents, search index, tables, conversations and
activity log, so one company's documents can never turn up in another's
search, tables or answers: they are never in the same index or database.
"""

import logging
import shutil
import sqlite3
import time
from pathlib import Path
from threading import Lock

from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.rag_agent import build_agent
from app.services.activity import ActivityLog
from app.services.ingest_queue import IngestQueue
from app.services.table_extractor import extract_tables
from app.services.table_store import TableStore
from app.services.vector_store import FaissVectorStore

logger = logging.getLogger(__name__)

# What a workspace folder holds; also what a single-company install kept
# directly in data/ before workspaces existed.
CONTENTS = (
    "documents", "vectorstore", "tables.sqlite", "app.sqlite",
    "conversations.sqlite", "conversations.sqlite-wal", "conversations.sqlite-shm",
)


class Workspace:
    def __init__(self, folder: Path, embedding_service, plan=lambda: {}, limit_access=None):
        self.data_dir = Path(folder)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.store = FaissVectorStore(embedding_service)
        # One lock for every read and write of the store. Uploads hold it only
        # while a group of files is saved.
        self.store_lock = Lock()
        if (self.data_dir / "vectorstore" / "index.faiss").exists():
            self.store.load(str(self.data_dir / "vectorstore"))

        # Conversations persist in SQLite so threads survive restarts. FastAPI
        # runs handlers in worker threads; SqliteSaver locks the connection.
        self.connection = sqlite3.connect(self.data_dir / "conversations.sqlite", check_same_thread=False)

        self.tables = TableStore(self.data_dir / "tables.sqlite")
        # Read the tables of documents added before tables were supported.
        for source in {d.metadata["source"] for d in self.store.documents} - self.tables.sources():
            path = self.data_dir / "documents" / Path(source).name
            try:
                self.tables.add(source, extract_tables(str(path)) if path.exists() else [])
            except Exception:
                logger.exception("Could not read tables in %s", source)

        self.activity = ActivityLog(self.data_dir / "app.sqlite")
        self.agent = build_agent(self.store, self.store_lock, SqliteSaver(self.connection), self.tables)
        self.uploads = IngestQueue(self.data_dir, self.store, self.store_lock, self.tables, self.activity)
        self.uploads.document_limit = lambda: plan().get("max_documents")
        if limit_access:
            self.uploads.limit_access = limit_access

    def purge(self, days: int) -> int:
        """Delete conversations (and their questions and ratings) older than
        `days`. Returns how many conversations were deleted."""

        before = time.time() - days * 86400
        threads = self.activity.stale_threads(before)
        for thread_id in threads:
            self.agent.checkpointer.delete_thread(thread_id)
        self.activity.forget(threads, before)
        return len(threads)

    def close(self) -> None:
        self.uploads.stop()
        self.connection.close()


class Workspaces:
    """Workspaces opened on first use and kept open.

    ponytail: every open workspace keeps its index in memory and one upload
    thread; fine for dozens of companies on one server. Close idle ones (or
    move to a shared vector database) when that stops fitting.
    """

    def __init__(self, root: Path, embedding_service, platform=None):
        self.root = Path(root)
        self.embedding_service = embedding_service
        # For each workspace's current plan limits (read when used).
        self.platform = platform
        self.open: dict[str, Workspace] = {}
        self.lock = Lock()
        # When each workspace last had old conversations deleted.
        self.purged: dict[str, float] = {}

    def folder(self, workspace_id: str) -> Path:
        if not workspace_id.isalnum():
            raise ValueError("Bad workspace id")
        return self.root / workspace_id

    def get(self, workspace_id: str) -> Workspace:
        with self.lock:
            if workspace_id not in self.open:
                plan, limit_access = (lambda: {}), None
                if self.platform:
                    plan = lambda: self.platform.workspace(workspace_id) or {}  # noqa: E731
                    limit_access = lambda source, groups: self.platform.set_document_groups(  # noqa: E731
                        workspace_id, source, groups)
                self.open[workspace_id] = Workspace(self.folder(workspace_id), self.embedding_service, plan, limit_access)
            workspace = self.open[workspace_id]
        self.keep_tidy(workspace_id, workspace)
        return workspace

    def keep_tidy(self, workspace_id: str, workspace: Workspace) -> None:
        """At most once a day per workspace, delete conversations older than
        the company's retention setting."""

        if not self.platform or time.time() - self.purged.get(workspace_id, 0) < 86400:
            return
        self.purged[workspace_id] = time.time()
        days = (self.platform.workspace(workspace_id) or {}).get("retention_days")
        if days:
            try:
                if deleted := workspace.purge(days):
                    logger.info("Deleted %d conversations older than %d days", deleted, days)
            except Exception:
                logger.exception("Could not delete old conversations")

    def delete(self, workspace_id: str) -> None:
        """Close a workspace and delete its folder: documents, index, logs."""

        with self.lock:
            workspace = self.open.pop(workspace_id, None)
            if workspace:
                workspace.close()
            shutil.rmtree(self.folder(workspace_id), ignore_errors=True)

    def close_all(self) -> None:
        with self.lock:
            for workspace in self.open.values():
                workspace.close()
            self.open.clear()


def import_single_company_data(data_dir: Path, folder: Path) -> list[str]:
    """Copy what a single-company install kept in data/ into the first
    workspace, so its documents and conversations carry over. Copies, so the
    originals stay where they were. Returns what was copied."""

    copied = []
    folder.mkdir(parents=True, exist_ok=True)
    for name in CONTENTS:
        source = Path(data_dir) / name
        if not source.exists():
            continue
        if source.is_dir():
            shutil.copytree(source, folder / name, dirs_exist_ok=True)
        else:
            shutil.copy2(source, folder / name)
        copied.append(name)
    return copied
