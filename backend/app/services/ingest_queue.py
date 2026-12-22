"""Adding many documents at once.

Uploads are saved to disk and queued. One worker reads and chunks them, then
embeds each group of files in one call (about a third faster than file by
file; embedding is nearly all the time) without holding the store lock, so
questions keep being answered, and writes the index once per group.

Each job's files and a small job.json wait in data/incoming until they are
read, so files still queued when the server stops are picked up again at the
next start. A zip that was being read is read again; files from it that were
already added then show as already added.

ponytail: one worker thread per workspace; a shared job queue (e.g. a
database table) if uploads need several workers or servers.
"""

import json
import logging
import queue
import shutil
import threading
import time
import zipfile
from collections import deque
from pathlib import Path
from uuid import uuid4

from app.services.ingestion import ingest_file
from app.services.table_extractor import extract_tables

logger = logging.getLogger(__name__)

SUPPORTED_TYPES = {".txt", ".pdf", ".docx", ".csv", ".xlsx"}
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_ZIP_FILES = 2000
MAX_ZIP_BYTES = 500 * 1024 * 1024
COMMIT_FILES = 25  # files per index write
COMMIT_SECONDS = 10.0  # or sooner, so a long batch becomes searchable as it goes
FINISHED = {"added", "duplicate", "failed", "unpacked"}
KEEP_JOBS = 50

SUPPORTED_TEXT = "Supported types: .txt, .pdf, .docx, .csv, .xlsx, or a .zip of them"


def megabytes(size: int) -> str:
    return f"{size / 1024 / 1024:.0f} MB"


class IngestQueue:
    def __init__(self, data_dir: Path, store, store_lock, tables, activity,
                 document_limit=None, limit_access=None):
        self.data_dir = Path(data_dir)
        self.incoming = self.data_dir / "incoming"
        self.store = store
        self.store_lock = store_lock
        self.tables = tables
        self.activity = activity

        self.jobs: dict[str, dict] = {}
        self.jobs_lock = threading.Lock()
        self.work: queue.Queue = queue.Queue()
        # Files found inside a zip go before everything else queued.
        self.front: deque = deque()
        self.stopping = threading.Event()
        # Names being processed, so two uploads of one name can't both be
        # added. Case doesn't count: on Windows and macOS Report.txt and
        # report.txt are the same file, and one would overwrite the other.
        self.claimed: set[str] = set()
        # The plan's document limit, or None.
        self.document_limit = document_limit or (lambda: None)
        # Records which groups may read a document (source, group ids).
        # Called before the document becomes searchable.
        self.limit_access = limit_access or (lambda source, group_ids: None)

        self._resume()
        self.worker = threading.Thread(target=self._run, name="ingest", daemon=True)
        self.worker.start()

    # --- Submitting --------------------------------------------------------

    def submit(self, uploads: list, role: str, group_ids: list[str] | None = None) -> dict:
        """Save uploaded files (FastAPI UploadFile) and queue them. Returns the
        job. With group_ids, every file (also inside a zip) is readable only by
        those groups from the moment it can be found."""

        job = {
            "id": uuid4().hex, "created_at": time.time(), "role": role,
            "files": [], "done": threading.Event(), "closed": False, "groups": list(group_ids or []),
        }
        folder = self.incoming / job["id"]

        for index, upload in enumerate(uploads):
            # Base name only, so a name can't point outside the folder.
            name = Path((upload.filename or "").replace("\\", "/")).name
            entry = self._entry(name)
            entry["size_bytes"] = upload.size
            job["files"].append(entry)

            problem = self._check(name, upload.size)
            if problem:
                self._finish(job, entry, "failed", problem, code=400)
                continue

            path = folder / str(index) / name
            path.parent.mkdir(parents=True)
            try:
                copied = copy_limited(upload.file, path)
            except ValueError:
                self._finish(job, entry, "failed", f"Larger than {megabytes(MAX_FILE_BYTES)}", code=413)
                continue
            except OSError:
                logger.exception("Could not store an upload")
                self._finish(job, entry, "failed", "Could not store this file; its name may not be allowed", code=422)
                continue
            entry["size_bytes"] = copied
            entry["path"] = path

        self._save_job(job)
        with self.jobs_lock:
            self.jobs[job["id"]] = job
            for old in list(self.jobs)[:-KEEP_JOBS]:
                if self.jobs[old]["done"].is_set():
                    del self.jobs[old]

        for entry in job["files"]:
            if entry["status"] == "waiting":
                self.work.put((job, entry))
        self.work.put((job, None))  # marks the end of this job's files
        return job

    def _save_job(self, job: dict) -> None:
        """What's needed to pick the job up again after a restart."""

        folder = self.incoming / job["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "job.json").write_text(json.dumps({
            "id": job["id"], "created_at": job["created_at"], "role": job["role"], "groups": job["groups"],
            "files": [{"name": e["name"], "path": str(e["path"]), "size_bytes": e["size_bytes"]}
                      for e in job["files"] if e.get("path")],
        }), encoding="utf-8")

    def _resume(self) -> None:
        """Queue again the files of jobs that hadn't finished when the server stopped."""

        if not self.incoming.exists():
            return
        with self.store_lock:
            held = {d.metadata["source"].casefold() for d in self.store.documents}
        for folder in sorted(self.incoming.iterdir(), key=lambda path: path.stat().st_mtime):
            saved = folder / "job.json"
            try:
                record = json.loads(saved.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                shutil.rmtree(folder, ignore_errors=True)
                continue
            job = {**record, "files": [], "done": threading.Event(), "closed": False}
            for item in record["files"]:
                entry = self._entry(item["name"])
                entry.update(size_bytes=item["size_bytes"], path=Path(item["path"]))
                if item["name"].casefold() in held:
                    entry.update(status="added", detail="Added before the server restarted")
                elif not entry["path"].exists():
                    entry.update(status="failed", error="Lost when the server restarted; add it again", code=500)
                job["files"].append(entry)
            self.jobs[job["id"]] = job
            for entry in job["files"]:
                if entry["status"] == "waiting":
                    self.work.put((job, entry))
            self.work.put((job, None))
            logger.info("Picked up an unfinished upload of %d files", len(job["files"]))

    def _entry(self, name: str) -> dict:
        return {"name": name, "status": "waiting", "size_bytes": None, "chunks": None,
                "tables": None, "error": None, "code": None, "detail": None}

    def _check(self, name: str, size: int | None) -> str | None:
        if not name:
            return "The file has no name"
        if Path(name).suffix.lower() not in SUPPORTED_TYPES | {".zip"}:
            return SUPPORTED_TEXT
        if size is not None and size > MAX_FILE_BYTES:
            return f"Larger than {megabytes(MAX_FILE_BYTES)}"
        return None

    # --- Reading -------------------------------------------------------------

    def _run(self) -> None:
        pending: list[tuple[dict, dict, list, list]] = []
        since = time.monotonic()

        while True:
            try:
                job, entry = self.front.popleft() if self.front else self.work.get(timeout=1)
            except queue.Empty:
                if pending:
                    self._commit(pending)
                    pending = []
                continue

            if job is None or self.stopping.is_set():
                if pending:
                    self._commit(pending)
                return

            if entry is not None:
                try:
                    if item := self._read(job, entry):
                        if not pending:
                            since = time.monotonic()
                        pending.append(item)
                except Exception:
                    logger.exception("Could not process %s", entry["name"])
                    self._finish(job, entry, "failed", "Something went wrong reading this file", code=500)

            # Commit when the group is full, old enough, or there's nothing else to do.
            if pending and (
                len(pending) >= COMMIT_FILES
                or time.monotonic() - since >= COMMIT_SECONDS
                or self.work.empty()
            ):
                self._commit(pending)
                pending = []

            if entry is None:
                job["closed"] = True
                self._check_done(job)

    def _read(self, job: dict, entry: dict):
        path: Path = entry["path"]

        if path.suffix.lower() == ".zip":
            self._unpack(job, entry)
            return None

        name = entry["name"]
        with self.store_lock:
            exists = any(d.metadata["source"].casefold() == name.casefold() for d in self.store.documents)
        if exists or name.casefold() in self.claimed:
            self._finish(job, entry, "duplicate", f"{name} is already ingested", code=409)
            return None

        # Checked per file as it's read, so files inside a zip count too.
        limit = self.document_limit()
        if limit is not None:
            with self.store_lock:
                held = len({d.metadata["source"].casefold() for d in self.store.documents} | self.claimed)
            if held >= limit:
                self._finish(job, entry, "failed", f"Your plan allows {limit} documents", code=403)
                return None

        self.claimed.add(name.casefold())
        entry["status"] = "reading"
        started = time.monotonic()
        try:
            chunks = ingest_file(str(path))
            found = extract_tables(str(path))
        except Exception as error:
            self.claimed.discard(name.casefold())
            self._finish(job, entry, "failed", f"Could not read {name}: {error}", code=422)
            return None

        entry["seconds"] = time.monotonic() - started
        return job, entry, chunks, found

    def _unpack(self, job: dict, entry: dict) -> None:
        """Queue the supported files inside a zip as files of the same job."""

        folder = entry["path"].parent / "unpacked"
        try:
            archive = zipfile.ZipFile(entry["path"])
        except zipfile.BadZipFile:
            self._finish(job, entry, "failed", "Not a readable .zip file", code=422)
            return

        with archive:
            members = [
                info for info in archive.infolist()
                if not info.is_dir()
                and not any(part.startswith((".", "__MACOSX")) for part in Path(info.filename).parts)
            ]
            usable = [m for m in members if Path(m.filename).suffix.lower() in SUPPORTED_TYPES]
            if len(usable) > MAX_ZIP_FILES:
                self._finish(job, entry, "failed", f"More than {MAX_ZIP_FILES} files inside", code=413)
                return
            # Sizes in a zip can lie, so copying checks them again.
            if sum(m.file_size for m in usable) > MAX_ZIP_BYTES:
                self._finish(job, entry, "failed", f"Unpacks to more than {megabytes(MAX_ZIP_BYTES)}", code=413)
                return

            added = []
            for number, member in enumerate(usable):
                inner = self._entry(Path(member.filename).name)
                inner["size_bytes"] = member.file_size
                inner["inside"] = entry["name"]
                path = folder / str(number) / inner["name"]
                path.parent.mkdir(parents=True)
                try:
                    with archive.open(member) as source:
                        inner["size_bytes"] = copy_limited(source, path)
                except ValueError:
                    inner.update(status="failed", error=f"Larger than {megabytes(MAX_FILE_BYTES)}", code=413)
                except (RuntimeError, zipfile.BadZipFile, NotImplementedError, OSError):
                    inner.update(status="failed", error="Could not unpack (encrypted or damaged)", code=422)
                else:
                    inner["path"] = path
                added.append(inner)

        skipped = len(members) - len(usable)
        with self.jobs_lock:
            index = job["files"].index(entry)
            job["files"][index + 1:index + 1] = added
        for inner in added:
            if inner["status"] == "failed":
                self._log(job, inner)
        self._finish(
            job, entry, "unpacked",
            detail=f"{len(usable)} {'file' if len(usable) == 1 else 'files'}"
            + (f", {skipped} of another type skipped" if skipped else ""),
        )
        self.front.extend((job, inner) for inner in added if inner["status"] == "waiting")

    # --- Committing ----------------------------------------------------------

    def _commit(self, pending: list) -> None:
        documents = self.data_dir / "documents"
        documents.mkdir(parents=True, exist_ok=True)
        chunks = [chunk for _, _, file_chunks, _ in pending for chunk in file_chunks]
        started = time.monotonic()
        try:
            vectors = self.store.embedding_service.embed_documents(chunks)
        except Exception:
            logger.exception("Could not embed a group of documents")
            vectors = None
        share = (time.monotonic() - started) / len(pending)

        with self.store_lock:
            try:
                if vectors is None:
                    raise RuntimeError("embedding failed")
                for job, entry, _, found in pending:
                    if job["groups"]:
                        self.limit_access(entry["name"], job["groups"])
                    shutil.move(entry["path"], documents / entry["name"])
                    self.tables.add(entry["name"], found)
                self.store.add_embedded(chunks, vectors)
                self.store.save(str(self.data_dir / "vectorstore"))
            except Exception:
                logger.exception("Could not save a group of documents")
                for job, entry, *_ in pending:
                    if job["groups"]:
                        self.limit_access(entry["name"], [])
                    self.store.remove_source(entry["name"])
                    self.tables.remove(entry["name"])
                    (documents / entry["name"]).unlink(missing_ok=True)
                failed = True
            else:
                failed = False

        for job, entry, file_chunks, found in pending:
            self.claimed.discard(entry["name"].casefold())
            entry["seconds"] = entry.get("seconds", 0.0) + share
            if failed:
                self._finish(job, entry, "failed", "Could not save the index", code=500)
            else:
                entry.update(chunks=len(file_chunks), tables=len(found))
                self._finish(job, entry, "added")

    def _finish(self, job: dict, entry: dict, status: str, error: str | None = None,
                code: int | None = None, detail: str | None = None) -> None:
        entry.update(status=status, error=error, code=code, detail=detail)
        if status != "unpacked":
            self._log(job, entry)
        self._check_done(job)

    def _log(self, job: dict, entry: dict) -> None:
        try:
            self.activity.upload(
                source=entry["name"], role=job["role"], size_bytes=entry["size_bytes"],
                status="added" if entry["status"] == "added" else "failed",
                chunks=entry["chunks"], tables=entry["tables"],
                error=entry["error"], seconds=entry.get("seconds", 0.0),
            )
        except Exception:
            logger.exception("Could not log an upload")

    def _check_done(self, job: dict) -> None:
        # Done once its end marker has been reached and every file has finished;
        # the last files may still be in a group waiting to be committed.
        if job["closed"] and all(entry["status"] in FINISHED for entry in job["files"]):
            # Cleared first: once a job says it's done, nothing of it is left
            # to be picked up again after a restart.
            shutil.rmtree(self.incoming / job["id"], ignore_errors=True)
            job["done"].set()

    # --- Reading state -------------------------------------------------------

    def snapshot(self, job: dict) -> dict:
        with self.jobs_lock:
            files = [
                {key: value for key, value in entry.items() if key not in ("path", "code")}
                for entry in job["files"]
            ]
        counts = {status: 0 for status in ("waiting", "reading", "added", "duplicate", "failed")}
        for entry in files:
            if entry["status"] in counts:
                counts[entry["status"]] += 1
        return {
            "id": job["id"], "created_at": job["created_at"], "done": job["done"].is_set(),
            "counts": counts, "files": files,
        }

    def get(self, job_id: str) -> dict | None:
        with self.jobs_lock:
            job = self.jobs.get(job_id)
        return job and self.snapshot(job)

    def recent(self) -> list[dict]:
        with self.jobs_lock:
            jobs = list(self.jobs.values())
        return [self.snapshot(job) for job in reversed(jobs)]

    def stop(self) -> None:
        """Finish the current group and drop the rest."""

        self.stopping.set()
        self.work.put((None, None))
        self.worker.join(timeout=60)


def copy_limited(source, path: Path) -> int:
    """Copy at most MAX_FILE_BYTES; ValueError (and nothing left) beyond that."""

    copied = 0
    with path.open("wb") as target:
        while block := source.read(1024 * 1024):
            copied += len(block)
            if copied > MAX_FILE_BYTES:
                target.close()
                path.unlink()
                raise ValueError("too large")
            target.write(block)
    return copied
