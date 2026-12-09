# Agentic RAG Enterprise Knowledge Assistant

[![CI](https://github.com/githubvishal1234/agentic-rag-enterprise-knowledge-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/githubvishal1234/agentic-rag-enterprise-knowledge-assistant/actions/workflows/ci.yml)

An agentic RAG assistant that answers questions over enterprise documents
(policies, handbooks) with grounded, cited answers. A LangGraph agent decides
when to retrieve, which tool to call and how to proceed across multiple steps,
instead of following a fixed retrieve-then-generate chain.

Built with **Python, LangChain, LangGraph, FAISS, embeddings and tool
calling**, served by FastAPI with a React frontend. Works with Claude or any
OpenAI-compatible model (OpenAI, Gemini, Groq, or Ollama running locally).

**→ Full setup and usage guide: [RUNNING.md](RUNNING.md)**  
**→ Improvement plan: [ROADMAP.md](ROADMAP.md)**

## Quick start

```powershell
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt
npm install --prefix frontend
copy .env.example .env          # then add your API key, see RUNNING.md section 3
npm run build --prefix frontend
.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open http://localhost:8000, add documents (samples in `data/sample` and
`data/eval_corpus`), and ask a question. Or with Docker:

```powershell
docker build -t knowledge-assistant .
docker run -p 8000:8000 --env-file .env -v knowledge-assistant-data:/app/data knowledge-assistant
```

## How it works

```
upload ─► load (txt/pdf/docx) ─► LangChain Documents ─► chunk ─► embed ─► FAISS + BM25
                                                                              │
question ─► LangGraph agent (LangChain chat model, tool calling)              │
              │   ▲                                                           │
              ▼   │   ToolNode: search_documents ── hybrid search ────────────┘
           tools ─┘            read_document, list_documents, calculate
              │
              ▼
           answer with citations [file#chunk] ─► parsed into cited segments ─► web app
```

**Ingestion pipeline.** Text, PDF and Word files are loaded into LangChain
`Document`s, split with LangChain's `RecursiveCharacterTextSplitter` (500
characters, 100 overlap), embedded locally with `all-MiniLM-L6-v2`
(sentence-transformers) and indexed in FAISS, with a BM25 keyword index over
the same chunks.

**LangGraph workflow.** The graph manages retrieval, tool execution,
response generation and workflow state:

| Node | Role |
|---|---|
| `model` | LangChain chat model with the tools bound; decides the next step |
| `tools` | LangGraph `ToolNode` running the chosen tools in parallel |
| `give_up` | Ends a turn cleanly if the agent exceeds 6 tool rounds |

State is LangGraph's `MessagesState`, persisted in SQLite so conversations
survive restarts and follow-up questions keep context.

**Tools** (LangChain `@tool`), chosen by the agent per question:

| Tool | Used for |
|---|---|
| `search_documents` | Hybrid search: FAISS vectors + BM25 keywords, merged with Reciprocal Rank Fusion |
| `read_document` | Reading consecutive passages when a search hit is cut off |
| `list_documents` | Questions about what the knowledge base contains |
| `calculate` | Arithmetic such as remaining leave days or trip costs (safe evaluator, no `eval`) |

**Grounded answers.** Every passage the model sees carries a citation key
such as `[leave_policy.txt#3]`. The agent is instructed to answer only from
tool results and cite each claim; the keys are parsed into citations shown
beside the answer. When the documents don't cover a question, the agent says
so instead of guessing.

## Features

- Agentic RAG with multi-step tool calling (one search per part of a
  multi-part question, follow-up reads, calculations).
- Hybrid retrieval with Reciprocal Rank Fusion and stopword filtering.
- Sentence-level citations, shown as margin notes with the quoted passage.
- Streaming: tool calls and answer text appear as the agent works.
- Conversation memory persisted in SQLite; recent conversations in the UI.
- Optional sign-in with employee and admin roles.
- Pluggable LLM through LangChain: Claude, OpenAI, Gemini, Groq or Ollama.
- Docker image, GitHub Actions CI, 58 automated tests.
- Evaluation sets for retrieval and answer quality.

| Path | Contents |
|---|---|
| `backend/app/agents/rag_agent.py` | LangGraph agent, tools and graph |
| `backend/app/rag/llm.py` | LangChain chat model selection and citation handling |
| `backend/app/rag/generator.py` | One-shot RAG answers (`/query`) |
| `backend/app/services/` | Loading, chunking, embeddings, FAISS store, BM25 |
| `backend/app/main.py` | FastAPI endpoints |
| `frontend/` | React web app |
| `evaluation/` | Eval cases and runners |
| `docs/` | BRD and FRD (Word) |

## Results

On 26 answerable questions over the eval corpus (lookups, paraphrases,
exact terms such as form codes, and multi-part questions), the passage
holding the answer is in the top 4 search results for:

| Retrieval | Found |
|---|---|
| Vector search only | 24 / 26 |
| Hybrid (vector + BM25) | 24 / 26 |
| Hybrid + stopword filtering | **26 / 26** |

**Answer quality** (Groq, `openai/gpt-oss-120b`; all 31 questions: 26
answerable across lookups, paraphrases, exact terms and multi-part
questions, plus 5 the documents can't answer). A pass needs the right facts
*and* a citation to the right source file, or a correct decline:

| App | Passed | Tokens / question (median): answerable / unanswerable | Latency (median): answerable / unanswerable |
|---|---|---|---|
| Plain RAG (`/query`) | **31 / 31** | 684 / 682 | 0.9 s / 4.5 s |
| Agent (`/chat`) | **31 / 31** | 1,595 / 12,849 | 8.8 s / 86 s |

What the numbers say, and don't:

- **Both apps answered every question correctly and declined all 5 it
  shouldn't answer** (95% interval 89-100%). On this corpus the eval no
  longer separates the agent from plain RAG on accuracy: it needs harder
  questions and real documents (see ROADMAP.md).
- **The difference is cost.** The agent searched once per part on
  multi-part questions, but on unanswerable questions it made 7 tool calls
  before declining, about 19x the tokens of plain RAG. The agent's latencies are inflated
  by waits on Groq's free-tier rate limit (about 1.4 s per answerable
  question when not rate-limited, in the pilot).
- **Two fixes came from reading the transcripts.** gpt-oss writes citation
  keys in full-width brackets (`【leave_policy.txt#2】`), which the parser
  dropped (fixed, with a test). And the grader was too strict on wording
  ("three‑month mark" vs "3 months", non-breaking hyphens) and too loose on
  numbers ("13 months" contained "3 months"); both fixed and the stored
  answers re-graded. The grader fix was made after seeing the outputs.

## Tests

59 backend tests (scripted LLM responses, no key needed), including one
through LangChain's real `ChatOpenAI` class against a mocked API, plus a
frontend build and a Docker build-and-run check on every push:

```powershell
cd backend
..\.venv\Scripts\python -m pytest
```

## Accounts and tables

Add ledgers, trial balances, invoices or any table as **CSV, Excel (.xlsx), Word
or PDF**. Totals run over every row in a read-only SQLite database, and balance
sheets, profit and loss, trial balances and common ratios are computed in Python
with decimal arithmetic. The model chooses what to compute; it never does the
sums. "How this was calculated" under an answer shows the query or statement.
Try it with [data/sample/general_ledger.csv](data/sample/general_ledger.csv).

Know the limits:

- Accounts are classified from a type or group column, otherwise from their
  names. Ones it can't place are listed and left out, never guessed.
- A statement that doesn't balance is shown with a warning, not adjusted.
- PDF tables need ruling lines. Scanned PDFs and old `.xls` files are not read.
- Dates like 03/04/2025 are read as day/month unless the column shows otherwise.
- Documents from different files are only added together when asked.
- Check figures before relying on them for filing, audit or tax.

## Adding many documents

Pick files, pick a whole folder, drop files or folders, or upload a `.zip`.
Files go to the server in requests of up to 100 and are read in the background
by a queue: embedded in groups (about 30% faster per file than one at a time)
and written to the index once per group, outside the lock that searches use,
so questions are answered while a large upload runs. Each file becomes
searchable as its group is saved. Duplicates, unsupported types and unreadable
files are reported per file, and the page picks an upload back up after a
reload. API: `POST /ingest/batch` (returns a job), `GET /ingest/jobs/{id}`.

Limits: 50 MB per file, 100 files per request, and a zip may hold up to 2,000
supported files and 500 MB unpacked. Files still queued when the server stops
are dropped and need adding again.

## Activity

Questions, timings, token use, uploads and answer ratings are recorded in
`data/app.sqlite`. The Dashboard shows totals to everyone signed in; only admins
see individual questions.
