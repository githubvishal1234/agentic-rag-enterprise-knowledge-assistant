"""Adding many documents at once."""

import io
import time
import zipfile

from conftest import join, workspace_of
from fastapi.testclient import TestClient

from app import main
from app.api import documents
from app.services import ingest_queue


def finished(client, job_id, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/ingest/jobs/{job_id}").json()
        if job["done"]:
            return job
        time.sleep(0.05)
    raise AssertionError("the upload job did not finish")


def text_files(count, prefix="note"):
    return [("files", (f"{prefix}_{n}.txt", f"Policy {n}: the code word is word{n}.".encode())) for n in range(count)]


def zipped(entries: dict) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in entries.items():
            archive.writestr(name, body)
    return data.getvalue()


def statuses(job):
    return {entry["name"]: entry["status"] for entry in job["files"]}


def test_many_files_are_indexed_in_groups(client, monkeypatch):
    saves = []
    store = workspace_of(client).store
    original = store.save
    monkeypatch.setattr(store, "save", lambda d: (saves.append(len(store.documents)), original(d)))

    response = client.post("/ingest/batch", files=text_files(60))
    assert response.status_code == 202
    job = finished(client, response.json()["id"])

    assert job["counts"]["added"] == 60
    assert len(client.get("/documents").json()) == 60
    # Written a few times, not once per file.
    assert 1 <= len(saves) <= 60 // ingest_queue.COMMIT_FILES + 2
    answer = client.post("/query", json={"question": "code word word42", "k": 1}).json()
    assert answer["sources"][0]["source"] == "note_42.txt"
    assert (workspace_of(client).data_dir / "documents" / "note_42.txt").exists()
    assert not any((workspace_of(client).data_dir / "incoming").iterdir())


def test_mixed_batch_reports_each_file(client, docs_dir):
    files = [
        *text_files(2),
        ("files", ("note_0.txt", b"same name twice")),
        ("files", ("blank.txt", b"   ")),
        ("files", ("picture.png", b"\x89PNG")),
        ("files", ("../../escape.txt", b"Kept inside the folder.")),
        ("files", ("general_ledger.csv", (docs_dir / "general_ledger.csv").read_bytes())),
    ]
    job = finished(client, client.post("/ingest/batch", files=files).json()["id"])

    assert [(e["name"], e["status"]) for e in job["files"]] == [
        ("note_0.txt", "added"), ("note_1.txt", "added"), ("note_0.txt", "duplicate"),
        ("blank.txt", "failed"), ("picture.png", "failed"), ("escape.txt", "added"),
        ("general_ledger.csv", "added"),
    ]
    assert "Supported types" in job["files"][4]["error"]
    assert job["files"][6]["tables"] == 1
    assert job["counts"] == {"waiting": 0, "reading": 0, "added": 4, "duplicate": 1, "failed": 2}

    # A second upload of an existing name is a duplicate too.
    again = finished(client, client.post("/ingest/batch", files=text_files(1)).json()["id"])
    assert statuses(again) == {"note_0.txt": "duplicate"}

    uploads = client.get("/admin/uploads").json()
    assert len(uploads) == 8 and sum(u["status"] == "failed" for u in uploads) == 4


def test_zip_files_are_unpacked(client):
    archive = zipped({
        "policies/leave.txt": "Everyone gets 22 days of leave.",
        "policies/deep/travel.txt": "Book economy for short trips.",
        "__MACOSX/policies/._leave.txt": "junk",
        ".hidden.txt": "hidden",
        "logo.png": "not text",
        "inner.zip": zipped({"x.txt": "nested"}).decode("latin-1"),
    })
    job = finished(client, client.post("/ingest/batch", files=[("files", ("policies.zip", archive))]).json()["id"])

    assert statuses(job) == {"policies.zip": "unpacked", "leave.txt": "added", "travel.txt": "added"}
    assert job["files"][0]["detail"] == "2 files, 2 of another type skipped"
    assert job["files"][1]["inside"] == "policies.zip"

    # The single-file endpoint takes a zip too and waits for it.
    body = client.post("/ingest", files={"file": ("more.zip", zipped({"a.txt": "Alpha.", "b.txt": "Beta."}))}).json()
    assert body["chunks"] == 2 and [f["status"] for f in body["files"]] == ["unpacked", "added", "added"]


def test_limits(client, monkeypatch):
    monkeypatch.setattr(ingest_queue, "MAX_FILE_BYTES", 1000)
    monkeypatch.setattr(ingest_queue, "MAX_ZIP_FILES", 3)
    files = [
        ("files", ("big.txt", b"x" * 1001)),
        ("files", ("bad.zip", b"not a zip")),
        ("files", ("many.zip", zipped({f"{n}.txt": "x" for n in range(4)}))),
        # Unpacks past the limit even though the zip is small.
        ("files", ("bomb.zip", zipped({"huge.txt": "x" * 5000}))),
    ]
    job = finished(client, client.post("/ingest/batch", files=files).json()["id"])

    errors = {entry["name"]: entry["error"] for entry in job["files"]}
    assert errors["big.txt"] == "Larger than 0 MB"
    assert errors["bad.zip"] == "Not a readable .zip file"
    assert errors["many.zip"] == "More than 3 files inside"
    assert statuses(job) == {"big.txt": "failed", "bad.zip": "failed", "many.zip": "failed", "bomb.zip": "unpacked", "huge.txt": "failed"}
    assert job["counts"]["failed"] == 4  # bomb.zip's file failed too
    assert client.get("/documents").json() == []

    too_many = [("files", (f"{n}.txt", b"x")) for n in range(documents.MAX_FILES_PER_REQUEST + 1)]
    assert client.post("/ingest/batch", files=too_many).status_code == 413


def test_questions_are_answered_while_files_are_read(client, monkeypatch):
    client.post("/ingest", files={"file": ("first.txt", b"The office opens at nine.")})
    slow = ingest_queue.ingest_file

    def reading_slowly(path):
        time.sleep(1.5)
        return slow(path)

    monkeypatch.setattr(ingest_queue, "ingest_file", reading_slowly)
    job_id = client.post("/ingest/batch", files=text_files(1, "slow")).json()["id"]
    time.sleep(0.2)

    started = time.monotonic()
    assert client.get("/documents").status_code == 200
    client.post("/query", json={"question": "When does the office open?"})
    assert time.monotonic() - started < 1.0  # not waiting for the file being read

    assert finished(client, job_id)["counts"]["added"] == 1


def test_jobs_need_an_admin(client):
    assert TestClient(main.app).post("/ingest/batch", files=text_files(1)).status_code == 401
    member = join(client)
    assert member.post("/ingest/batch", files=text_files(1)).status_code == 403
    assert member.get("/ingest/jobs").status_code == 403
    assert member.get("/ingest/jobs/abc").status_code == 403


def test_recent_jobs_and_unknown_jobs(client):
    job = finished(client, client.post("/ingest/batch", files=text_files(3)).json()["id"])
    [listed] = client.get("/ingest/jobs").json()
    assert listed["id"] == job["id"] and listed["files"] == []  # added files left out
    assert client.get("/ingest/jobs/nope").status_code == 404


def test_a_group_that_cannot_be_saved_is_rolled_back(client, monkeypatch):
    def broken(directory):
        raise OSError("disk full")

    monkeypatch.setattr(workspace_of(client).store, "save", broken)
    job = finished(client, client.post("/ingest/batch", files=text_files(3)).json()["id"])

    assert job["counts"]["failed"] == 3
    assert {entry["error"] for entry in job["files"]} == {"Could not save the index"}
    assert client.get("/documents").json() == []
    assert not (workspace_of(client).data_dir / "documents" / "note_0.txt").exists()

    # Once saving works again the same files can be added.
    monkeypatch.undo()
    assert finished(client, client.post("/ingest/batch", files=text_files(3)).json()["id"])["counts"]["added"] == 3


def test_unfinished_uploads_are_picked_up_after_a_restart(client):
    import json

    from conftest import restarted_app

    client.post("/ingest", files={"file": ("already.txt", b"Added before the restart.")})
    folder = workspace_of(client).data_dir
    # What the queue leaves on disk when the server stops mid-upload.
    job = folder / "incoming" / "abc123"
    (job / "0").mkdir(parents=True)
    (job / "0" / "waiting.txt").write_text("Still in the queue when the server stopped.", encoding="utf-8")
    (job / "job.json").write_text(json.dumps({
        "id": "abc123", "created_at": 1.0, "role": "owner", "groups": [],
        "files": [
            {"name": "waiting.txt", "path": str(job / "0" / "waiting.txt"), "size_bytes": 44},
            {"name": "already.txt", "path": str(job / "1" / "already.txt"), "size_bytes": 25},
            {"name": "gone.txt", "path": str(job / "2" / "gone.txt"), "size_bytes": 3},
        ],
    }), encoding="utf-8")

    with restarted_app() as restarted:
        listed = finished(restarted, "abc123")
        assert statuses(listed) == {"waiting.txt": "added", "already.txt": "added", "gone.txt": "failed"}
        assert {d["source"] for d in restarted.get("/documents").json()} == {"already.txt", "waiting.txt"}
    assert not job.exists()  # cleared once done


def test_upload_jobs_are_saved_until_done(client, monkeypatch):
    import threading

    gate = threading.Event()
    original = ingest_queue.ingest_file
    monkeypatch.setattr(ingest_queue, "ingest_file", lambda path: (gate.wait(5), original(path))[1])
    job_id = client.post("/ingest/batch", files=text_files(2)).json()["id"]
    saved = workspace_of(client).data_dir / "incoming" / job_id / "job.json"
    assert saved.exists()
    gate.set()
    finished(client, job_id)
    assert not saved.exists()
