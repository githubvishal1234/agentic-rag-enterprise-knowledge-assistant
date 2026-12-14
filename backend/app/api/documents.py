"""Listing, reading, adding and removing documents."""

import shutil
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile

from app.core.audit import note
from app.core.auth import hidden_sources, is_admin, require_admin, require_member, require_user, workspace

router = APIRouter()


def note_upload(request: Request, files: list[UploadFile], group_ids: list[str]) -> None:
    names = [Path((f.filename or "").replace("\\", "/")).name for f in files]
    what = names[0] if len(names) == 1 else f"{len(names)} files"
    limited = [g["name"] for g in request.app.state.platform.groups(require_member(request)["workspace_id"])
               if g["id"] in group_ids]
    note(request, f"Uploaded {what}" + (f", limited to {', '.join(limited)}" if limited else ""))


def own_groups(request: Request, group_ids: list[str]) -> list[str]:
    """The groups, checked to be the company's own, or 400."""

    mine = {g["id"] for g in request.app.state.platform.groups(require_member(request)["workspace_id"])}
    if not set(group_ids) <= mine:
        raise HTTPException(400, "Unknown group")
    return sorted(set(group_ids))

MAX_FILES_PER_REQUEST = 100


@router.get("/documents")
def documents(request: Request, user: dict = Depends(require_member)):
    state = workspace(request)
    hidden = hidden_sources(request)
    limited = request.app.state.platform.document_groups(user["workspace_id"])

    with state.store_lock:
        counts = Counter(
            document.metadata["source"]
            for document in state.store.documents
        )

    table_counts = Counter(table["source"] for table in state.tables.tables())
    listing = []

    for source, chunks in sorted(counts.items()):
        if source in hidden:
            continue
        # Size and date come from the stored upload; None if it's missing.
        path = state.data_dir / "documents" / Path(source).name
        stat = path.stat() if path.exists() else None
        listing.append({
            "source": source,
            "chunks": chunks,
            "tables": table_counts[source],
            "size_bytes": stat.st_size if stat else None,
            "uploaded_at": stat.st_mtime if stat else None,
            # Which groups may read it (empty: everyone). Only admins see this.
            **({"groups": limited.get(source, [])} if is_admin(user["role"]) else {}),
        })

    return listing


@router.get("/documents/{source}/chunks", dependencies=[Depends(require_user)])
def document_chunks(source: str, request: Request):
    """A document's passages in order, for previewing a cited source."""

    state = workspace(request)
    if source in hidden_sources(request):
        raise HTTPException(404, f"{source} is not in the knowledge base")

    with state.store_lock:
        chunks = [
            {"text": document.page_content, **document.metadata}
            for document in state.store.documents
            if document.metadata["source"] == source
        ]

    if not chunks:
        raise HTTPException(404, f"{source} is not in the knowledge base")

    return sorted(chunks, key=lambda chunk: chunk["chunk_id"])


@router.post("/ingest")
def ingest(
    file: UploadFile, request: Request, role: str = Depends(require_admin),
    group_ids: list[str] = Form(default=[]),
):
    """Add one document (or a .zip) and wait until it is searchable. With
    group_ids, only those groups (and admins) can read it."""

    uploads = workspace(request).uploads
    groups = own_groups(request, group_ids)
    note_upload(request, [file], groups)
    job = uploads.submit([file], role, groups)
    job["done"].wait()
    files = [entry for entry in job["files"] if entry["status"] != "unpacked"]

    if len(files) == 1 and files[0]["status"] != "added":
        raise HTTPException(files[0]["code"] or 422, files[0]["error"])

    added = [entry for entry in files if entry["status"] == "added"]
    return {
        "source": file.filename and Path(file.filename).name,
        "chunks": sum(entry["chunks"] for entry in added),
        "tables": sum(entry["tables"] for entry in added),
        **({"files": uploads.snapshot(job)["files"]} if len(files) > 1 else {}),
    }


@router.post("/ingest/batch", status_code=202)
def ingest_batch(
    files: list[UploadFile], request: Request, role: str = Depends(require_admin),
    group_ids: list[str] = Form(default=[]),
):
    """Queue many documents (and .zip files) and return at once. Follow the
    job with GET /ingest/jobs/{id}. With group_ids, only those groups (and
    admins) can read them."""

    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(413, f"Send at most {MAX_FILES_PER_REQUEST} files per request")

    uploads = workspace(request).uploads
    groups = own_groups(request, group_ids)
    note_upload(request, files, groups)
    return uploads.snapshot(uploads.submit(files, role, groups))


@router.get("/ingest/jobs", dependencies=[Depends(require_admin)])
def ingest_jobs(request: Request):
    """Recent upload jobs, newest first, e.g. to pick up after a page reload."""

    return [
        {**job, "files": [entry for entry in job["files"] if entry["status"] != "added"]}
        for job in workspace(request).uploads.recent()
    ]


@router.get("/ingest/jobs/{job_id}", dependencies=[Depends(require_admin)])
def ingest_job(job_id: str, request: Request):
    job = workspace(request).uploads.get(job_id)
    if job is None:
        raise HTTPException(404, "No such upload job")
    return job


@router.delete("/documents/{source}", dependencies=[Depends(require_admin)])
def delete_document(source: str, request: Request):
    state = workspace(request)

    with state.store_lock:
        removed = state.store.remove_source(source)

        if not removed:
            raise HTTPException(404, f"{source} is not in the knowledge base")

        state.tables.remove(source)
        vectorstore_dir = state.data_dir / "vectorstore"
        if state.store.documents:
            state.store.save(str(vectorstore_dir))
        else:
            shutil.rmtree(vectorstore_dir, ignore_errors=True)

        # Base name only, as in uploads, so this can't reach outside the folder.
        (state.data_dir / "documents" / Path(source).name).unlink(missing_ok=True)

    note(request, f"Removed {source}")
    # A later upload with this name starts open to everyone, as uploads do.
    request.app.state.platform.set_document_groups(require_member(request)["workspace_id"], source, [])

    return {"source": source, "removed_chunks": removed}
