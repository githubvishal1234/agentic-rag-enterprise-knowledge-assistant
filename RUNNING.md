# Running the Agentic RAG Enterprise Knowledge Assistant

A step-by-step guide to installing, configuring and running this project:
the FastAPI backend, the web app, Docker, sign-in, tests and
evaluations. Commands are for **Windows PowerShell**; macOS/Linux
equivalents are noted where they differ.

**Contents**

1. [What you need](#1-what-you-need)
2. [Install (once)](#2-install-once)
3. [Choose an AI model and add your key](#3-choose-an-ai-model-and-add-your-key)
4. [Run the app](#4-run-the-app)
5. [Use it](#5-use-it)
6. [Accounts, companies and access](#6-accounts-companies-and-access)
7. [Run with Docker](#7-run-with-docker)
8. [Tests](#8-tests)
9. [Evaluations](#9-evaluations)
10. [API reference](#10-api-reference)
11. [Where data is stored](#11-where-data-is-stored)
12. [Troubleshooting](#12-troubleshooting)

---

## 1. What you need

| Tool | Version | Check with |
|---|---|---|
| Python | 3.11 | `python --version` |
| Node.js | 20 or newer (24 recommended) | `node --version` |
| Git | any | `git --version` |
| An AI model | one of the options in [section 3](#3-choose-an-ai-model-and-add-your-key) | |
| Docker (optional) | any recent | `docker --version` |

About 3 GB of disk space for Python packages (PyTorch) and the embedding
model. No GPU is needed.

## 2. Install (once)

Get the code (skip if you already have the folder):

```powershell
git clone https://github.com/githubvishal1234/agentic-rag-enterprise-knowledge-assistant.git
cd agentic-rag-enterprise-knowledge-assistant
```

Create a Python virtual environment and install the backend:

```powershell
python -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt
```

> macOS/Linux: `python3 -m venv .venv` then `.venv/bin/pip install -r backend/requirements.txt`.
> On Linux, install CPU-only PyTorch first to avoid a multi-GB GPU build:
> `.venv/bin/pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu`

Install the frontend:

```powershell
npm install --prefix frontend
```

Create your settings file from the template:

```powershell
copy .env.example .env
```

> macOS/Linux: `cp .env.example .env`

## 3. Choose an AI model and add your key

Everything except answering questions works without a model: uploading
documents, search, the web app. To get answers, open `.env` in a text editor
and fill in **one** option. Each option is already written out in
`.env.example`; uncomment its lines (remove the leading `#`) and paste your key.

| Option | Cost | Key from | What to set in `.env` |
|---|---|---|---|
| **A. Claude** (default, best citations) | Paid | https://platform.claude.com | `ANTHROPIC_API_KEY=sk-ant-...` |
| **B. OpenAI** | Paid | https://platform.openai.com/api-keys | `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-5-mini`, `LLM_API_KEY=sk-...` |
| **C. Google Gemini** | Free tier | https://aistudio.google.com/apikey | `LLM_PROVIDER=openai`, `LLM_MODEL=gemini-2.5-flash`, `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `LLM_API_KEY=...` |
| **D. Groq** | Free tier | https://console.groq.com/keys | `LLM_PROVIDER=openai`, `LLM_MODEL=openai/gpt-oss-120b`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_API_KEY=gsk_...` |
| **E. Ollama** (local) | Free | none, install from https://ollama.com | `LLM_PROVIDER=openai`, `LLM_MODEL=qwen2.5:7b`, `LLM_BASE_URL=http://localhost:11434/v1` |

For Ollama, download the model once before starting the backend:

```powershell
ollama pull qwen2.5:7b
```

How the options differ:

- Every provider runs through LangChain (`ChatAnthropic` for Claude,
  `ChatOpenAI` for the rest), so all of them get the same tools, streaming
  and citations.
- The model cites passages by key, such as `[leave_policy.txt#3]`; the app
  turns those into markers and margin notes. Capable models do this
  reliably; small local models sometimes skip citations or use the tools
  less well.
- Model names change over time. If one is rejected, check the provider's
  current model list and update `LLM_MODEL`.

The backend reads `.env` when it starts, so **restart it after editing**.
Settings can also be passed as normal environment variables, which take
priority over `.env`:

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
```

## 4. Run the app

### Option 1: development (two terminals, live reload)

**Terminal 1, the backend** (from the project folder):

```powershell
.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000 --reload
```

Wait for `Application startup complete`. The first start downloads the
embedding model (about 90 MB) and takes a minute.

**Terminal 2, the frontend:**

```powershell
npm run dev --prefix frontend
```

Open **http://localhost:5173**. The dev server forwards API calls to port 8000.

### Option 2: one server

Build the web app once, then run only the backend; it serves the app too:

```powershell
npm run build --prefix frontend
.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open **http://localhost:8000**. Rebuild after changing anything in `frontend/`.

To let other computers on your network reach it, add `--host 0.0.0.0` and
open `http://<your-ip>:8000` (allow port 8000 in Windows Firewall). Create
your company's account first ([section 6](#6-accounts-companies-and-access)).

## 5. Use it

1. **Add documents**: on *Documents*, click *Add documents* or *Add a folder*, or
   drop files there. Text, PDF, Word (`.docx`), Excel (`.xlsx`), CSV and `.zip`
   files work, up to 50 MB each. Samples are in `data\sample` (including a
   ledger, a payroll register and a trial balance) and `data\eval_corpus` (11
   fictional policy documents).
2. **Ask a question**: type in the box at the bottom and press Enter
   (Shift+Enter for a new line). With accounts loaded, ask for totals,
   *"Prepare the balance sheet from the general ledger"*, profit for a month, or
   ratios. Name the company or file if you have several.
3. **Check the answer**: numbered markers match the quoted passages beside the
   answer; click one to open the document there. For figures, open *How this was
   calculated*. *Was this right?* records a rating.
4. **Follow up**: the conversation remembers earlier questions. *New
   conversation* starts fresh; *Recent conversations* reopens old ones.
5. **Remove a document**: click *Remove* in its row on *Documents*.
6. **See how it's going**: *Dashboard* shows questions, answer times and token
   use; *Admin* (admins only) shows each question and upload.

If a red notice says answers are off, the backend has no AI model set:
see [section 3](#3-choose-an-ai-model-and-add-your-key).

## 6. Accounts, companies and access

Everyone signs in with their own email and password. Each company that signs
up gets its own **workspace**: its own documents, search index, tables,
conversations and logs, kept apart from every other company's.

1. **First sign-up.** On a new server, open the app and choose *Create a
   company account*. You become that company's **owner**. If the `data` folder
   already held documents from before accounts existed, they are copied (not
   moved) into this first company.
2. **More companies.** After the first, sign-up is closed unless
   `ASSISTANT_SIGNUP=open` is set in `.env`.
3. **Colleagues.** On *Team*, create an invitation link (member or admin) and
   send it. It works once, for 7 days.
4. **Roles.** Members ask questions and read documents. Admins also add and
   remove documents, manage people and groups, and see the Admin page. Owners
   also manage owners; a company always keeps one.
5. **Who can read what.** On *Team*, create groups (such as HR) and choose
   their members. On *Documents*, use *Who can read* to limit a document to
   groups. Others in the company can't list, preview, search or total it, and
   the assistant can't use it in their answers. Admins and owners read
   everything. New uploads start open to everyone.
6. **Branding.** Admins set the company's name, colour and logo in
   *Settings*. `ASSISTANT_PRODUCT_NAME` sets the product's name on the
   sign-in page.
7. **Forgotten passwords.** On *Team*, an admin creates a *Password reset
   link* (one use, 24 hours) and sends it. Changing or resetting a password
   signs that person out everywhere else.
8. **Their data.** Owners download everything as a zip, or delete the
   company, in *Settings*.
9. **Running the service.** Put your email in `ASSISTANT_OPERATOR_EMAILS` to
   get the *Operator* page: every company's people, documents, questions and
   tokens this month; plan names and limits (people, documents, questions a
   month); suspending, reactivating and deleting companies. Companies that
   sign up themselves can start with limits from
   `ASSISTANT_DEFAULT_MAX_USERS`, `ASSISTANT_DEFAULT_MAX_DOCUMENTS` and
   `ASSISTANT_DEFAULT_MAX_QUESTIONS_MONTH`.

Set `ASSISTANT_SECRET` to any long random text, or everyone is signed out
whenever the server restarts. Behind HTTPS, also set `ASSISTANT_HTTPS_ONLY=1`.

- Sessions last 8 hours. Ten failed sign-ins in 15 minutes for one address or
  one email block further tries until the 15 minutes are over.
- Passwords are stored as salted scrypt hashes, at least 10 characters.
- A conversation belongs to the person who started it. Admins can see the
  questions asked in their company on the Admin page.
- Each person can ask 20 questions a minute (`ASSISTANT_QUESTIONS_PER_MINUTE`).
- Email is optional. Without it, admins copy invitation and reset links and
  send them. With `ASSISTANT_SMTP_HOST`, `ASSISTANT_SMTP_FROM` and
  `ASSISTANT_PUBLIC_URL` set (see `.env.example`), invitations can be emailed,
  reset links go to the person's inbox, and *Forgot your password?* appears
  on the sign-in page.
- **History of changes.** Admins see who changed what (people, roles, groups,
  who can read a document, uploads, branding, plan changes, sign-ins) on the
  *Changes* tab of the Admin page.
- **Keeping conversations.** Admins choose in *Settings* how long
  conversations and the question log are kept; older ones are deleted daily.
- **Figures in answers.** An amount in an answer that matches nothing the
  assistant looked up is listed under the answer with a warning. It can't
  catch a real figure put on the wrong row.

Behind a reverse proxy, start uvicorn with `--proxy-headers` and
`--forwarded-allow-ips` set to the proxy's address; otherwise everyone seems to
come from one address, and one person's failed sign-ins block them all. Run one
server process: the limits and the upload queues live in its memory.

## 7. Run with Docker

Build the image (includes the backend, the built web app and the embedding
model):

```powershell
docker build -t knowledge-assistant .
```

Run it with your `.env` settings and a volume that keeps documents,
the search index and conversations:

```powershell
docker run -p 8000:8000 --env-file .env -v knowledge-assistant-data:/app/data knowledge-assistant
```

Open **http://localhost:8000**.

Using Ollama from inside Docker: `localhost` means the container itself, so
set `LLM_BASE_URL=http://host.docker.internal:11434/v1` in `.env`.

To deploy it on a server with HTTPS, see [DEPLOY.md](DEPLOY.md).

## 8. Tests

The backend tests use fake AI responses, so they need no key and cost nothing:

```powershell
cd backend
..\.venv\Scripts\python -m pytest
cd ..
npm test --prefix frontend
npm run lint --prefix frontend
```

GitHub Actions runs the same checks, builds the web app, and builds and starts
the Docker image on every push to `main` and every pull request.

## 9. Evaluations

`evaluation/cases.jsonl` holds 31 questions over the fictional company
documents in `data/eval_corpus/`, each with the passage that answers it
and the facts the answer must contain. `evaluation/cases.md` lists them.

### Retrieval eval (free, no key)

Checks whether search finds each question's passage in its top 4 results:

```powershell
.venv\Scripts\python evaluation\run_retrieval_eval.py --variant baseline --method vector
.venv\Scripts\python evaluation\run_retrieval_eval.py --variant v2 --method hybrid
```

Current result: vector search 24/26, hybrid search 26/26.

### Answer eval (uses your AI model, costs money)

Runs the questions through the real app and checks each answer contains
the expected facts and cites the right document. For the 5 questions the
documents can't answer, it checks the model says so instead of inventing
an answer. Start with a 5-question pilot:

```powershell
.venv\Scripts\python evaluation\run_answer_eval.py --variant baseline --app query --limit 5
```

With Claude it prints the measured cost; multiply by about 6 for the
whole set. Then run everything, plain RAG (`query`) and the agent (`chat`):

```powershell
.venv\Scripts\python evaluation\run_answer_eval.py --variant baseline --app query
.venv\Scripts\python evaluation\run_answer_eval.py --variant v1 --app chat
```

Results land in `.claude/hillclimb/answers/`. If a run is interrupted, run
the same command again: finished questions are skipped. Token usage is
recorded for every provider; cost is calculated for Claude models and shows
as "not measured" for others (add their prices to `PRICES` in
`evaluation/run_answer_eval.py` to see it).

### Accounts eval (uses your AI model)

Asks 12 questions about the sample ledger, payroll register and trial balance
and checks the figures and the cited file (about 65K tokens):

```powershell
.venv\Scripts\python evaluation\run_accounts_eval.py
```

Results go to `evaluation/accounts_results.json`. Last run: 11/12 (all 12 had
the right figures; one left out its citation).

## 10. API reference

Interactive docs: **http://localhost:8000/docs**

| Endpoint | What it does | Who |
|---|---|---|
| `GET /health` | Status; whether a model is configured | anyone |
| `POST /signup` | New company and its owner: `{"company", "name", "email", "password"}` | anyone, while sign-up is open |
| `POST /login`, `POST /logout`, `GET /me` | Sign in and out; who is signed in | anyone |
| `GET /invites/{token}`, `POST /invites/{token}/accept` | Open and accept an invitation | anyone with the link |
| `POST /account/password` | Change your password | member |
| `GET /documents` | Files you may read | member |
| `GET /documents/{name}/chunks` | A document's passages | member who may read it |
| `POST /ingest` | Add one file (text, PDF, Word, Excel, CSV or `.zip`) and wait | admin |
| `POST /ingest/batch` | Queue up to 100 files; returns a job | admin |
| `GET /ingest/jobs`, `GET /ingest/jobs/{id}` | Progress of uploads | admin |
| `DELETE /documents/{name}` | Remove a file | admin |
| `PUT /documents/{name}/access` | Limit to groups: `{"group_ids": [...]}`; `[]` opens it | admin |
| `POST /query` | One-shot answer: `{"question", "k"}` | member |
| `POST /chat` | Agent answer: `{"message", "thread_id"?}` | member |
| `POST /chat/stream` | Same as `/chat`, streamed as Server-Sent Events | member |
| `GET /chat/{thread_id}` | A conversation so far | whoever started it |
| `PUT /feedback` | Rate an answer | whoever asked |
| `GET /stats`, `GET /settings` | Dashboard figures; your account and the server's setup | member |
| `GET /team`, `POST /team/invites`, `DELETE /team/invites/{id}` | People and invitations | admin |
| `PATCH /team/users/{id}`, `DELETE /team/users/{id}` | Change a role; remove someone | admin (owners for owners) |
| `GET /groups`, `POST /groups`, `PUT /groups/{id}/members`, `DELETE /groups/{id}` | Groups | admin |
| `GET /branding`, `GET /branding/logo` | Company name, colour, logo | member |
| `PUT /branding`, `PUT /branding/logo`, `DELETE /branding/logo` | Change them | admin |
| `GET /admin/queries`, `GET /admin/uploads` | Logs of questions and uploads | admin |
| `POST /team/users/{id}/reset` | A password reset link for someone | admin (owners for owners) |
| `GET /reset/{token}`, `POST /reset/{token}` | Open a reset link; set the new password | anyone with the link |
| `GET /account/export` | Everything the company stored, as a zip | owner |
| `DELETE /account/company` | Delete the company: `{"company": "<its name>"}` | owner |
| `GET /operator/workspaces` | Every company with its usage this month | operator |
| `PATCH /operator/workspaces/{id}` | Plan, limits, suspend or reactivate | operator |
| `DELETE /operator/workspaces/{id}` | Delete a company: `{"company": "<its name>"}` | operator |

Uploads (`/ingest`, `/ingest/batch`) also take `group_ids` form fields to
limit the files to groups from the start.

Everything a person sees and changes is inside their own company.
Too many requests answer `429` with a `Retry-After` header; a request body over
1 MB (110 MB for uploads) answers `413`.

Example without the web app:

```powershell
curl.exe -c cookies.txt -X POST http://localhost:8000/login -H "Content-Type: application/json" -d '{\"email\": \"you@example.com\", \"password\": \"your-password\"}'
curl.exe -b cookies.txt -F "file=@data/sample/company_it_policy.txt" http://localhost:8000/ingest
curl.exe -b cookies.txt -X POST http://localhost:8000/chat -H "Content-Type: application/json" -d '{\"message\": \"What are the password rules?\"}'
```

## 11. Where data is stored

| Path | Contents |
|---|---|
| `data/platform.sqlite` | Companies, people (hashed passwords), invitations, groups, who can read what |
| `data/workspaces/<id>/documents/` | A company's uploaded files |
| `data/workspaces/<id>/vectorstore/` | Its search index (FAISS + chunk texts) |
| `data/workspaces/<id>/conversations.sqlite` | Its conversations |
| `data/workspaces/<id>/tables.sqlite` | Tables read from its documents, for calculations |
| `data/workspaces/<id>/app.sqlite` | Its question and upload log, ratings, conversation owners |
| `data/workspaces/<id>/brand/logo` | Its logo |
| `.env` | Your keys and settings |

All of these are in `.gitignore`. To start over with an empty knowledge
base, stop the server and delete `data/platform.sqlite` and `data/workspaces`.

The server logs one JSON line per request to its console: route, status and
time, without file names, questions or conversation ids. Each response carries
the same id in `X-Request-ID`.

## 12. Troubleshooting

| Problem | Fix |
|---|---|
| "Answers are off until the server has an AI model configured" | Fill in one option in `.env` ([section 3](#3-choose-an-ai-model-and-add-your-key)) and restart the backend. |
| "Can't reach the server" in the web app | Start the backend (section 4) and reload the page. |
| "The AI service rejected the server's key" | The API key is wrong or expired. |
| "The AI service doesn't offer the configured model" | `LLM_MODEL` isn't a model your provider offers; check its model list. |
| "The AI service can't be reached" | No internet, or with Ollama: start it (`ollama serve`) and check `LLM_BASE_URL`. |
| "The AI service has reached its usage limit" | Your provider's rate or daily limit. The Admin page shows the provider's full message. |
| "Too many wrong passwords" | Wait 15 minutes, or restart the server. |
| Answers without citation markers | The model ignored the citation instructions; use a larger model. |
| First backend start is slow or fails offline | It downloads the embedding model once; connect to the internet for the first start. |
| `npm ci` fails with "Missing ... from lock file" | Run `npm install --prefix frontend`; the project's `frontend/.npmrc` keeps installs consistent. |
| Port 8000 or 5173 already in use | Add `--port 8001` to the backend command (and update `frontend/vite.config.js`), or stop the other program. |
| Signed out after every restart | Set `ASSISTANT_SECRET` in `.env`. |
| `docker build` is slow | It downloads PyTorch and the embedding model; later builds reuse the cache. |
