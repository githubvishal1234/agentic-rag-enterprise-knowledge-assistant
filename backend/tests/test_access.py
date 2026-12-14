"""Documents limited to groups: everyone else can't find, read or total them."""

import pytest
from conftest import join, workspace_of
from langchain_core.messages import AIMessage, ToolMessage
from test_agent import calls, model  # noqa: F401

PAYROLL = b"Name,Department,Pay\nAsha,HR,100\nBen,Sales,200\n"
POLICY = b"Annual leave is 22 days for everyone."


@pytest.fixture
def office(client):
    """Owner, an HR member and a Sales member; payroll limited to HR."""

    client.post("/ingest", files={"file": ("payroll.csv", PAYROLL)})
    client.post("/ingest", files={"file": ("leave_policy.txt", POLICY)})
    hr_person = join(client, email="hr@example.com", name="Hana HR")
    sales_person = join(client, email="sales@example.com", name="Sam Sales")

    hr = client.post("/groups", json={"name": "HR"}).json()
    hr_id = hr_person.get("/me").json()["user"]["id"]
    assert client.put(f"/groups/{hr['id']}/members", json={"user_ids": [hr_id]}).status_code == 200
    assert client.put("/documents/payroll.csv/access", json={"group_ids": [hr["id"]]}).status_code == 200
    return {"owner": client, "hr": hr_person, "sales": sales_person, "group": hr}


def tool_results(model):  # noqa: F811
    return [m.content for m in model.requests[-1] if isinstance(m, ToolMessage)]


def test_listing_preview_and_counts(office):
    sales, hr, owner = office["sales"], office["hr"], office["owner"]

    assert [d["source"] for d in sales.get("/documents").json()] == ["leave_policy.txt"]
    assert sales.get("/documents/payroll.csv/chunks").status_code == 404
    assert sales.get("/stats").json()["documents"] == 1
    assert sales.get("/stats").json()["tables"] == 0

    assert [d["source"] for d in hr.get("/documents").json()] == ["leave_policy.txt", "payroll.csv"]
    assert hr.get("/documents/payroll.csv/chunks").status_code == 200

    # Admins see everything, and which groups each document is limited to.
    listed = {d["source"]: d["groups"] for d in owner.get("/documents").json()}
    assert listed == {"leave_policy.txt": [], "payroll.csv": [office["group"]["id"]]}
    assert "groups" not in sales.get("/documents").json()[0]


def test_plain_search(office):
    found = office["sales"].post("/query", json={"question": "Asha Ben pay payroll", "k": 5}).json()
    assert {s["source"] for s in found["sources"]} == {"leave_policy.txt"}
    found = office["hr"].post("/query", json={"question": "Asha Ben pay payroll", "k": 5}).json()
    assert "payroll.csv" in {s["source"] for s in found["sources"]}


def test_the_agent_cannot_reach_limited_documents(office, model):  # noqa: F811
    model.replies = [
        calls(
            ("search_documents", {"query": "Asha Ben pay payroll"}),
            ("read_document", {"source": "payroll.csv"}),
            ("list_documents", {}),
            ("list_tables", {}),
        ),
        calls(
            ("query_table", {"sql": "SELECT SUM(pay) FROM payroll"}),
            ("query_table", {"sql": "SELECT name FROM sqlite_master"}),
            ("query_table", {"sql": "SELECT * FROM _tables"}),
            ("financial_statement", {"statement": "trial_balance", "table_names": ["payroll"]}),
        ),
        AIMessage("I can't see that."),
    ]
    assert office["sales"].post("/chat", json={"message": "What is Asha's pay?"}).status_code == 200

    results = tool_results(model)
    assert not any(secret in text for text in results for secret in ("Asha", "Ben", "Sales,200"))
    search, read, listing, tables, total, schema, meta, statement = results
    assert "payroll" not in search and "payroll.csv" not in listing
    assert "No document named" in read and tables == "There are no tables."
    for refused in (total, schema, meta):
        assert "only SELECT on the listed tables" in refused
    assert "No table named" in statement


def test_group_members_and_admins_can(office, model):  # noqa: F811
    for person in ("hr", "owner"):
        model.replies = [calls(("query_table", {"sql": "SELECT SUM(pay) AS total FROM payroll"})), AIMessage("300")]
        office[person].post("/chat", json={"message": "Total pay?"})
        assert "total\n300.0" in tool_results(model)[0]


def test_streamed_answers_apply_the_same_rules(office, model):  # noqa: F811
    model.replies = [calls(("read_document", {"source": "payroll.csv"})), AIMessage("No.")]
    response = office["sales"].post("/chat/stream", json={"message": "Show payroll"})
    assert response.status_code == 200
    assert "No document named" in tool_results(model)[0]


def test_opening_a_document_to_everyone_again(office):
    owner, sales = office["owner"], office["sales"]
    assert owner.put("/documents/payroll.csv/access", json={"group_ids": []}).status_code == 200
    assert sales.get("/documents/payroll.csv/chunks").status_code == 200


def test_only_admins_manage_groups_and_access(office):
    sales, group = office["sales"], office["group"]
    for method, path, body in [
        ("get", "/groups", None), ("post", "/groups", {"name": "Sales"}),
        ("put", f"/groups/{group['id']}/members", {"user_ids": []}),
        ("put", "/documents/payroll.csv/access", {"group_ids": []}),
        ("delete", f"/groups/{group['id']}", None),
    ]:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(sales, method)(path, **kwargs).status_code == 403


def test_group_rules(office):
    owner, group = office["owner"], office["group"]

    # Deleting the only group that may read a document would open it to all.
    refused = owner.delete(f"/groups/{group['id']}")
    assert refused.status_code == 409 and "payroll.csv" in refused.json()["detail"]

    assert owner.post("/groups", json={"name": "HR"}).status_code == 409
    assert owner.put("/documents/missing.txt/access", json={"group_ids": []}).status_code == 404
    assert owner.put("/documents/payroll.csv/access", json={"group_ids": ["made-up"]}).status_code == 400
    assert owner.put(f"/groups/{group['id']}/members", json={"user_ids": ["someone-else"]}).status_code == 400


def test_removed_people_leave_their_groups(office):
    owner, hr = office["owner"], office["hr"]
    hr_id = hr.get("/me").json()["user"]["id"]
    owner.delete(f"/team/users/{hr_id}")
    assert owner.get("/groups").json()[0]["members"] == []


def test_deleting_a_document_clears_its_limits(office):
    owner, sales = office["owner"], office["sales"]
    owner.delete("/documents/payroll.csv")
    owner.post("/ingest", files={"file": ("payroll.csv", b"Name,Pay\nNew,1\n")})
    assert sales.get("/documents/payroll.csv/chunks").status_code == 200


def test_groups_belong_to_one_company(office, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setenv("ASSISTANT_SIGNUP", "open")
    other = TestClient(main.app)
    other.post("/signup", json={"company": "Globex", "name": "G", "email": "g@globex.example", "password": "globex-password"})
    group_id = office["group"]["id"]
    assert other.get("/groups").json() == []
    assert other.put(f"/groups/{group_id}/members", json={"user_ids": []}).status_code == 404
    assert other.delete(f"/groups/{group_id}").status_code == 404
    assert workspace_of(other).store.documents == []


def test_choosing_groups_when_uploading(office):
    owner, sales, hr, group = office["owner"], office["sales"], office["hr"], office["group"]
    single = owner.post("/ingest", files={"file": ("salaries.txt", b"Asha earns 100.")}, data={"group_ids": [group["id"]]})
    assert single.status_code == 200

    import io
    import zipfile
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("bonus.txt", "Ben's bonus is 50.")
    job = owner.post("/ingest/batch", files=[("files", ("hr.zip", archive.getvalue()))], data={"group_ids": [group["id"]]})
    from test_bulk_upload import finished
    finished(owner, job.json()["id"])

    for name in ("salaries.txt", "bonus.txt"):
        assert sales.get(f"/documents/{name}/chunks").status_code == 404
        assert hr.get(f"/documents/{name}/chunks").status_code == 200
    assert owner.post("/ingest", files={"file": ("x.txt", b"x")}, data={"group_ids": ["made-up"]}).status_code == 400
