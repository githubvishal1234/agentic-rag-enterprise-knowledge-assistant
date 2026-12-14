"""Accounts eval: does the agent give the right figures from the right file?

    .venv\\Scripts\\python evaluation\\run_accounts_eval.py

Adds the sample ledger, payroll register and trial balance (two fictional
companies) to an empty knowledge base and asks evaluation/accounts_cases.jsonl
through the agent with the configured model. A pass needs every expected number
in the answer (to its last expected decimal) and a citation to the expected
file only. The expected numbers were worked out from the files, not by the app.
Uses about 80K tokens. Writes evaluation/accounts_results.json.
"""

import json
import re
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.agents.rag_agent import turn_usage  # noqa: E402
from app.api import chat  # noqa: E402
from app.rag import llm  # noqa: E402
from app.schemas.chat import ChatRequest  # noqa: E402

FILES = ["general_ledger.csv", "payslips.csv", "kestrel_trial_balance.xlsx"]


def numbers_in(answer: str) -> set[float]:
    """Numbers as people write them: 1,23,456.50 and 80 520 (thin spaces)."""

    text = re.sub(r"(?<=\d)[   ](?=\d{3})", "", answer)
    return {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def grade(case: dict, result: dict) -> dict:
    found = numbers_in(result["answer"])
    cited = {citation["source"] for citation in result["citations"]}
    return {
        "numbers": all(any(round(n, 2) == round(want, 2) for n in found) for want in case["numbers"]),
        "source": cited == {case["source"]},
    }


def run() -> None:
    if not llm.has_credentials():
        sys.exit("No LLM configured (see RUNNING.md)")

    cases = [json.loads(line) for line in (ROOT / "evaluation/accounts_cases.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = []

    with tempfile.TemporaryDirectory() as folder:
        main.DATA_DIR = Path(folder)
        with TestClient(main.app) as http:
            # A company of its own in the empty data folder.
            http.post("/signup", json={"company": "Eval", "name": "Eval", "email": "eval@example.com", "password": "eval-password-1"}).raise_for_status()
            workspace = main.app.state.workspaces.get(http.get("/me").json()["workspace"]["id"])
            for name in FILES:
                http.post("/ingest", files={"file": (name, (ROOT / "data/sample" / name).read_bytes())}).raise_for_status()

            for case in cases:
                thread_id = str(uuid4())
                started = time.monotonic()
                try:
                    result = chat.answer_with_agent(workspace, ChatRequest(message=case["question"]), thread_id, "admin")
                except Exception as error:  # a failed call is not a wrong answer
                    detail = getattr(error, "detail", error)
                    rows.append({"id": case["id"], "error": str(detail)})
                    print(f"  ERROR {case['id']}: {detail}")
                    continue
                messages = workspace.agent.get_state({"configurable": {"thread_id": thread_id}}).values["messages"]
                graded = grade(case, result)
                rows.append({
                    "id": case["id"], "pass": all(graded.values()), **graded,
                    "answer": result["answer"], "cited": sorted({c["source"] for c in result["citations"]}),
                    "tools": [call["name"] for call in result["tool_calls"]],
                    # Amounts the app warned about (none expected: these answers are checked).
                    "unchecked_figures": result["unchecked_figures"],
                    "tokens": sum(v or 0 for v in turn_usage(messages).values()),
                    "seconds": round(time.monotonic() - started, 1),
                })
                print(f"  {'pass' if rows[-1]['pass'] else 'FAIL'} {case['id']} {graded}")

    scored = [row for row in rows if "pass" in row]
    print(f"\n{sum(row['pass'] for row in scored)}/{len(scored)} passed, {len(rows) - len(scored)} not run; "
          f"{sum(row['tokens'] for row in scored)} tokens, {llm.model_name()}")
    (ROOT / "evaluation/accounts_results.json").write_text(
        json.dumps({"model": llm.model_name(), "date": time.strftime("%Y-%m-%d"), "results": rows}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    run()
