"""Figures from account documents. Expected values are worked out by hand."""

from pathlib import Path
from threading import Lock

import pytest
from docx import Document as DocxDocument
from langchain_core.messages import AIMessage, HumanMessage
from openpyxl import Workbook

from app.agents import rag_agent
from app.services import accounting
from app.services.ingestion import ingest_file
from app.services.table_extractor import clean_table, extract_tables, parse_number
from app.services.table_store import TableStore
from app.services.vector_store import FaissVectorStore
from test_agent import ask, calls, model, tool_messages  # noqa: F401


@pytest.fixture
def ledger(docs_dir, tmp_path):
    store = TableStore(tmp_path / "tables.sqlite")
    path = docs_dir / "general_ledger.csv"
    store.add(path.name, extract_tables(str(path)))
    return store


def make(kind, store, *names, **options):
    names = names or [t["name"] for t in store.tables()]
    return accounting.statement(kind, [(store.get(n), store.rows(n)) for n in names], **options)


def store_of(tmp_path, rows, label="Sheet1"):
    store = TableStore(tmp_path / "t.sqlite")
    store.add("x.xlsx", [clean_table(rows, "x.xlsx", label)])
    return store


@pytest.mark.parametrize("text, value", [
    ("1,23,456.50", 123456.5), ("1,234,567", 1234567), ("₹ 500", 500), ("Rs. 1,200", 1200),
    ("$1,200.00", 1200), ("(250.75)", -250.75), ("250-", -250), ("-1,000", -1000),
    ("1,200 Cr", -1200), ("1,200.00 Dr.", 1200), ("12.5%", 0.125), (7, 7),
    ("12 Main St", None), ("V001", None), ("", None), ("1.2.3", None), (True, None), ("12,34", None),
])
def test_numbers_as_accounts_write_them(text, value):
    assert parse_number(text) == value


def test_ledger_is_read_cleanly(ledger):
    [table] = ledger.tables()

    assert table["name"] == "general_ledger"
    assert table["title"].startswith("Northwind Traders")
    assert table["row_count"] == 20  # the Total row is not data
    assert [(c["name"], c["type"]) for c in table["columns"]] == [
        ("date", "text"), ("voucher", "text"), ("account", "text"), ("narration", "text"),
        ("debit", "number"), ("credit", "number"),
    ]
    assert "left out" in table["notes"][0]
    assert ledger.rows("general_ledger")[0]["date"] == "2025-04-01"


def test_totals_use_every_row(ledger):
    result = ledger.query("SELECT SUM(debit), SUM(credit) FROM general_ledger")
    assert result["rows"] == [[1201200.75, 1201200.75]]

    result = ledger.query("SELECT SUM(debit) AS rent FROM general_ledger WHERE account LIKE '%rent%'")
    assert (result["columns"], result["rows"], result["tables"]) == (["rent"], [[50000]], ["general_ledger"])


def test_long_tables_are_totalled_not_sampled(tmp_path):
    rows = [["Item", "Cost"], *([f"Item {n}", n] for n in range(1, 1001))]
    store = store_of(tmp_path, rows)

    assert store.query("SELECT SUM(cost) FROM x_sheet1")["rows"] == [[500500]]
    listing = store.query("SELECT * FROM x_sheet1 -- every row")
    assert len(listing["rows"]) == 50 and listing["truncated"] and listing["matched"] == 1000


@pytest.mark.parametrize("sql, shown, matched", [
    ("SELECT * FROM general_ledger", 20, 20),
    ("SELECT * FROM general_ledger LIMIT 5", 5, 20),
    ("select * from general_ledger limit 5 offset 2 ;", 5, 20),
    ("SELECT * FROM general_ledger LIMIT 2, 5", 5, 20),
    ("SELECT * FROM general_ledger LIMIT 100", 20, 20),
    ("SELECT account FROM general_ledger WHERE account = 'Rent Expense' ORDER BY debit DESC LIMIT 1", 1, 2),
    ("SELECT account, SUM(debit) FROM general_ledger GROUP BY account LIMIT 3", 3, 11),
    ("SELECT date FROM general_ledger UNION ALL SELECT date FROM general_ledger LIMIT 4", 4, 40),
    ("SELECT * FROM (SELECT * FROM general_ledger LIMIT 5)", 5, 5),  # a limit inside is part of the question
    ("SELECT * FROM general_ledger WHERE account = 'None' LIMIT 5", 0, 0),
])
def test_queries_say_how_many_rows_they_left_out(ledger, sql, shown, matched):
    result = ledger.query(sql)
    assert (len(result["rows"]), result["matched"]) == (shown, matched)


@pytest.mark.parametrize("sql", [
    "DELETE FROM general_ledger", "DROP TABLE general_ledger", "UPDATE general_ledger SET debit = 0",
    "INSERT INTO general_ledger (debit) VALUES (1)", "ATTACH DATABASE 'other.db' AS o",
    "PRAGMA writable_schema = 1", "SELECT 1; DROP TABLE general_ledger", "SELECT load_extension('x')",
    "VACUUM INTO 'copy.db'", "SELECT * FROM missing", "SELECT randomblob(1000000000)", "",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n",
])
def test_queries_can_only_read(ledger, sql, monkeypatch):
    monkeypatch.setattr("app.services.table_store.QUERY_SECONDS", 0.2)
    with pytest.raises(ValueError):
        ledger.query(sql)
    assert len(ledger.rows("general_ledger")) == 20


def test_balance_sheet(ledger):
    sheet = make("balance_sheet", ledger)

    # Bank 500000-120000-25000+150000-50000-25000+1200.25 = 431200.25
    # Receivables 60000, equipment 120000 -> assets 611200.25
    # Payables 30000.50 + salaries payable 40000 = 70000.50
    # Profit 211200.25 - (80000.50 + 50000 + 40000) = 41199.75
    assert sheet["summary"] == {
        # 431200.25 + 60000 over 70000.50; 70000.50 over 541199.75
        "current_assets": "491,200.25", "current_liabilities": "70,000.50",
        "current_ratio": "7.02", "debt_to_equity": "0.13",
        "total_assets": "611,200.25", "total_liabilities": "70,000.50",
        "total_equity_including_profit": "541,199.75",
        "total_liabilities_and_equity": "611,200.25", "balanced": True,
    }
    assert sheet["warnings"] == []
    assert ["Bank", "431,200.25"] in sheet["sections"][0]["lines"]


def test_profit_and_loss_for_a_period(ledger):
    assert make("profit_and_loss", ledger)["summary"] == {
        "total_income": "211,200.25", "total_expenses": "170,000.50", "net_profit": "41,199.75",
        "net_margin_percent": "19.51",
    }
    assert make("profit_and_loss", ledger, start="2025-05-01", end="2025-05-31")["summary"] == {
        "total_income": "1,200.25", "total_expenses": "65,000.00", "net_loss": "63,799.75",
        "net_margin_percent": "-5315.54",
    }
    with pytest.raises(ValueError, match="no account rows"):
        make("profit_and_loss", ledger, start="2030-01-01")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        make("profit_and_loss", ledger, start="May 2025")


def test_balance_sheet_as_of_a_date_balances(ledger):
    sheet = make("balance_sheet", ledger, end="2025-04-30")
    assert sheet["summary"]["total_assets"] == "685,000.00" and sheet["summary"]["balanced"]


def test_trial_balance(ledger):
    result = make("trial_balance", ledger)
    assert result["summary"]["balanced"]
    assert ["Accounts Payable", "", "30,000.50"] in result["sections"][0]["lines"]


def test_problems_are_reported_not_hidden(tmp_path):
    store = store_of(tmp_path, [
        ["Account", "Debit", "Credit"], ["Cash", 900, None], ["Sales", None, 1000], ["Zxq Holding", 50, None],
    ])
    sheet = make("balance_sheet", store)

    assert not sheet["summary"]["balanced"]
    text = accounting.statement_text(sheet)
    assert "differ by 50.00" in text and "Zxq Holding 50.00 Dr" in text and "does NOT balance" in text

    # Stating its type includes it.
    sheet = make("balance_sheet", store, overrides={"zxq holding": "asset"})
    assert sheet["summary"]["total_assets"] == "950.00"
    with pytest.raises(ValueError, match="must be one of"):
        make("balance_sheet", store, overrides={"Cash": "money"})


def test_balances_with_a_type_column(tmp_path):
    store = store_of(tmp_path, [
        ["Account name", "Type", "Balance"], ["HDFC 01", "Current Assets", "6,000"], ["Loan X", "Liabilities", "2,000"],
        ["Promoters", "Equity", "3,000"], ["Retail", "Revenue", "4,000"], ["Misc", "Cost of sales", "3,000"],
    ])
    sheet = make("balance_sheet", store)
    assert sheet["summary"]["balanced"] and sheet["summary"]["total_assets"] == "6,000.00"


def test_amounts_with_a_dr_cr_column_and_suffixes(tmp_path):
    side = store_of(tmp_path, [["Ledger", "Amount", "Dr/Cr"], ["Cash", 100, "Dr"], ["Capital", 100, "Cr"]])
    assert make("balance_sheet", side)["summary"]["balanced"]

    (tmp_path / "b").mkdir()
    suffix = store_of(tmp_path / "b", [["Ledger", "Closing balance"], ["Cash", "100 Dr"], ["Capital", "100 Cr"]])
    assert make("balance_sheet", suffix)["summary"]["total_assets"] == "100.00"


@pytest.mark.parametrize("name, kind", [
    ("Accounts Receivable", "asset"), ("Accounts Payable", "liability"), ("Salaries Payable", "liability"),
    ("Accrued Expenses", "liability"), ("Outstanding expenses", "liability"), ("Prepaid Insurance", "asset"),
    ("Unearned Revenue", "liability"), ("Accumulated Depreciation", "asset"), ("Depreciation", "expense"),
    ("Sales Tax Payable", "liability"), ("Input GST", "asset"), ("Output GST", "liability"), ("Bank Loan", "liability"),
    ("Bank Overdraft", "liability"), ("Interest on Loan", "expense"), ("Interest Received", "income"),
    ("Rent", "expense"), ("Vehicle Repairs", "expense"), ("Motor Vehicle", "asset"), ("Cash Discount", "expense"),
    ("Retained Earnings", "equity"), ("Drawings", "equity"), ("Cost of Goods Sold", "expense"),
    ("Sundry Debtors", "asset"), ("Sundry Creditors", "liability"), ("Opening Stock", "expense"),
    ("Closing Stock", "asset"), ("Machinery", "asset"), ("Qwerty", None),
])
def test_account_names(name, kind):
    assert accounting.classify(name) == kind


def test_dates_are_read_one_way_per_column():
    us = clean_table([["Date", "Amount"], ["03/04/2025", 1], ["03/25/2025", 2]], "x", "x")
    assert [r[0] for r in us.rows] == ["2025-03-04", "2025-03-25"]

    unsure = clean_table([["Date", "Amount"], ["03/04/2025", 1]], "x", "x")
    assert unsure.rows[0][0] == "2025-04-03" and "day/month" in unsure.notes[0]


def test_codes_totals_years_and_currencies():
    table = clean_table([
        ["Code", "Particulars", "2024", "2023"], ["0012", "Rent", "₹100", "90"], ["0013", "Total Gas Ltd", "$50", "40"],
        ["", "Total expenses", "150", "130"],
    ], "x", "x")
    assert table.numeric == ["2024", "2023"]
    assert [r[1] for r in table.rows] == ["Rent", "Total Gas Ltd"]
    assert any("mixes currencies" in note for note in table.notes)
    assert clean_table([["Name", "Team"], ["A", "B"]], "x", "x") is None


def test_excel_sheets_formulas_and_word_tables(tmp_path):
    book = Workbook()
    book.active.title = "Costs"
    for row in [["Item", "Cost"], ["Paper", 10], ["Ink", "=5*4"]]:
        book.active.append(row)
    notes = book.create_sheet("Notes")
    notes.append(["Approved by", "Finance"])
    book.save(tmp_path / "costs.xlsx")

    [table] = extract_tables(str(tmp_path / "costs.xlsx"))
    assert table.label == "Costs" and "no saved result" in table.notes[-1]
    chunks = ingest_file(str(tmp_path / "costs.xlsx"))
    assert {c.metadata["sheet"] for c in chunks} == {"Costs", "Notes"}

    word = DocxDocument()
    word.add_paragraph("Budget")
    grid = word.add_table(rows=2, cols=2)
    for cell, text in zip([c for r in grid.rows for c in r.cells], ["Dept", "Budget", "HR", "1,000"]):
        cell.text = text
    word.save(str(tmp_path / "budget.docx"))
    assert extract_tables(str(tmp_path / "budget.docx"))[0].rows == [["HR", 1000.0]]
    assert any("Dept: HR | Budget: 1,000" in c.page_content for c in ingest_file(str(tmp_path / "budget.docx")))


def test_agent_answers_from_tables(ledger, model, docs_dir, embedding_service):  # noqa: F811
    store = FaissVectorStore(embedding_service)
    store.add_documents(ingest_file(str(docs_dir / "general_ledger.csv")))
    agent = rag_agent.build_agent(store, Lock(), tables=ledger)
    model.replies = [
        calls(("query_table", {"sql": "SELECT SUM(debit) AS rent FROM general_ledger WHERE account = 'Rent Expense'"}),
              ("financial_statement", {"statement": "balance_sheet", "table_names": ["general_ledger"]}),
              ("query_table", {"sql": "DROP TABLE general_ledger"})),
        AIMessage("Rent was 50,000 [general_ledger.csv#0]."),
    ]

    result = ask(agent, "What did we spend on rent?")

    assert "financial_statement" in model.bound_tools
    query, sheet, refused = tool_messages(model.requests[1])
    assert "rent\n50000.0" in query.content and "Cite as: [general_ledger.csv#0]" in query.content
    assert "total_assets=611,200.25" in sheet.content
    assert refused.status == "error" and "only SELECT" in refused.content
    assert result["citations"][0]["source"] == "general_ledger.csv"
    assert [w["kind"] for w in result["workings"]] == ["query", "statement"]


def test_tables_with_the_same_columns_are_totalled_in_one_query(tmp_path, model, embedding_service):  # noqa: F811
    store = TableStore(tmp_path / "t.sqlite")
    for name, rows in [
        ("sales.csv", [["Name", "Pay"], ["A", "100"], ["B", "50"]]),
        ("finance.csv", [["Name", "Pay"], ["C", "25"]]),
        ("budget.csv", [["Department", "Budget"], ["Sales", "200"]]),
    ]:
        store.add(name, [clean_table(rows, name, Path(name).stem)])
    agent = rag_agent.build_agent(FaissVectorStore(embedding_service), Lock(), tables=store)
    union = "SELECT SUM(pay) AS total FROM (SELECT pay FROM sales UNION ALL SELECT pay FROM finance)"
    model.replies = [calls(("list_tables", {})), calls(("query_table", {"sql": union})), AIMessage("175")]

    ask(agent, "Total pay across departments?")

    [listing] = tool_messages(model.requests[1])
    assert listing.content.endswith("UNION ALL (check they belong to the same company and period): finance, sales")
    [total] = tool_messages(model.requests[2])[1:]
    assert "total\n175.0" in total.content and "finance.csv" in total.content and "sales.csv" in total.content


def test_the_model_is_told_when_its_limit_hid_rows(tmp_path, model, docs_dir, embedding_service):  # noqa: F811
    # What went wrong: LIMIT 5 returned SF-SAL-02's July and August rows, and
    # the model gave August's figures as September's, which it never looked up.
    register = docs_dir.parent / "payroll_test/payroll_documents/sales/sales_payroll_register.csv"
    store = TableStore(tmp_path / "t.sqlite")
    store.add(register.name, extract_tables(str(register)))
    agent = rag_agent.build_agent(FaissVectorStore(embedding_service), Lock(), tables=store)
    model.replies = [
        calls(("query_table", {"sql": "SELECT * FROM sales_payroll_register LIMIT 5"}),
              ("query_table", {"sql": "SELECT * FROM sales_payroll_register WHERE employee_id = 'SF-SAL-02'"})),
        AIMessage("Done."),
    ]

    result = ask(agent, "What was SF-SAL-02's net pay in September 2025?")

    peek, whole = tool_messages(model.requests[1])
    assert "only 5 of the 17 rows this query matches" in peek.content and "NOT looked up" in peek.content
    assert "NOT looked up" not in whole.content and "90040.0" in whole.content
    assert [w["matched"] for w in result["workings"]] == [17, 3]


def test_with_tables_a_missing_row_can_still_be_looked_up_near_the_end(ledger, model, embedding_service):  # noqa: F811
    # "Do not call any more tools" made the model answer from half a table.
    agent = rag_agent.build_agent(FaissVectorStore(embedding_service), Lock(), tables=ledger)
    model.replies = [
        *(calls(("search_documents", {"query": f"try {n}"})) for n in range(rag_agent.MAX_LOOKUP_ROUNDS)),
        AIMessage("Done."),
    ]
    ask(agent, "What was the rent in May?")

    prompts = [request[0].content for request in model.requests]
    assert rag_agent.TABLE_WRAP_UP_PROMPT in prompts[-1] and rag_agent.WRAP_UP_PROMPT not in prompts[-1]
    assert rag_agent.TABLE_WRAP_UP_PROMPT not in prompts[0]


def test_companies_are_never_mixed(ledger, model, docs_dir, embedding_service):  # noqa: F811
    other = clean_table([["Other Ltd"], ["Account", "Debit", "Credit"], ["Cash", 5, None], ["Capital", None, 5]],
                        "other.csv", "other")
    ledger.add("other.csv", [other])
    store = FaissVectorStore(embedding_service)
    store.add_documents(ingest_file(str(docs_dir / "general_ledger.csv")))
    agent = rag_agent.build_agent(store, Lock(), tables=ledger)
    both = {"statement": "balance_sheet", "table_names": ["general_ledger", "other"]}
    model.replies = [
        calls(("list_tables", {}), ("financial_statement", both), ("financial_statement", {**both, "combine_documents": True})),
        AIMessage("Done."),
    ]
    ask(agent, "Balance sheet?")

    listing, refused, combined = tool_messages(model.requests[1])
    assert 'titled "Other Ltd"' in listing.content and "Northwind Traders" in listing.content
    assert refused.status == "error" and "different documents" in refused.content
    assert "611,205.25" in combined.content


def test_undated_tables_warn_instead_of_pretending(tmp_path):
    store = store_of(tmp_path, [["Ledger", "Group", "Debit", "Credit"], ["Cash", "Current Assets", "Rs. 5", None],
                                ["Capital", "Equity", None, "Rs. 5"]])
    sheet = make("balance_sheet", store, end="2025-03-31")
    assert "no dates" in sheet["warnings"][0] and "2025" not in sheet["title"]
    [table] = store.tables()
    assert "group_name" in [c["name"] for c in table["columns"]]
    assert "Currency stated in the data: Rs." in table["notes"][0]


def test_requested_account_types_are_disclosed(ledger):
    sheet = make("balance_sheet", ledger, overrides={"Bank": "liability"})
    assert any("'Bank' was counted as liability on request" in note for note in sheet["notes"])


@pytest.mark.parametrize("question, needed", [
    ("Prepare the balance sheet", True), ("P&L for May?", True), ("What is the net profit margin?", True),
    ("What's the current ratio of Kestrel?", True), ("How much annual leave do I get?", False),
    ("What is the total rent?", False),
])
def test_statement_questions(question, needed):
    assert rag_agent.needs_statement([HumanMessage(question)]) is needed


def test_statement_questions_must_use_the_statement_tool(ledger, model, docs_dir, embedding_service):  # noqa: F811
    store = FaissVectorStore(embedding_service)
    store.add_documents(ingest_file(str(docs_dir / "general_ledger.csv")))
    agent = rag_agent.build_agent(store, Lock(), tables=ledger)
    sql = {"sql": "SELECT SUM(debit) FROM general_ledger"}
    model.replies = [
        calls(("query_table", sql), ("calculate", {"expression": "1 + 1"})),
        calls(("financial_statement", {"statement": "profit_and_loss", "table_names": ["general_ledger"]})),
        calls(("query_table", sql), ("calculate", {"expression": "1 + 1"})),
        AIMessage("Profit 41,199.75."),
    ]
    ask(agent, "What is the net profit?")

    messages = tool_messages(model.requests[-1])
    assert [m.status for m in messages] == ["error", "error", "success", "success", "success"]
    assert "financial_statement first" in messages[0].content
    asked = [rag_agent.STATEMENT_PROMPT in r[0].content for r in model.requests]
    assert asked == [True, True, False, False]


def test_calculator_functions():
    e = rag_agent.evaluate
    assert e("round(1250000 * 0.18, 2)") == 225000
    assert e("avg(10, 20, 60)") == 30 and e("max(3, 9, 4)") == 9 and e("sqrt(144)") == 12
    assert e("1,00,000 * 1.01 ** 12") == pytest.approx(112682.503)
    assert e("2^3") == 8
    assert e("1.01 ** 120") == pytest.approx(3.300387)
    assert e("pmt(0.01, 12, 100000)") == pytest.approx(8884.879, abs=0.01)
    assert e("npv(0.1, 110, 121)") == pytest.approx(200)
    for bad in ["9 ** 9 ** 9", "sum.__class__(1)", "eval(1)", "round(1, ndigits=2)", "(-1) ** 0.5"]:
        with pytest.raises(ValueError):
            e(bad)


def test_tables_follow_the_document(client, docs_dir):
    with (docs_dir / "general_ledger.csv").open("rb") as file:
        body = client.post("/ingest", files={"file": ("general_ledger.csv", file)}).json()
    assert body["tables"] == 1
    assert client.get("/documents").json()[0]["tables"] == 1
    assert client.get("/stats").json()["table_rows"] == 20

    client.delete("/documents/general_ledger.csv")
    assert client.get("/stats").json()["tables"] == 0
