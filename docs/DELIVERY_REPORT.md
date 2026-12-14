# Delivery report (10 December 2026)

The transformation of the Agentic RAG Enterprise Knowledge Assistant from a
single-screen retrieval app into a product, on the `agency-transformation`
branch ([pull request 1](https://github.com/githubvishal1234/agentic-rag-enterprise-knowledge-assistant/pull/1)).
`main` is unchanged until that is merged. The starting point is in
[AUDIT.md](AUDIT.md).

## Before and after

| | Before | Now |
|---|---|---|
| Screens | One | Assistant, Documents, Dashboard, Admin, Settings, Sign-in |
| Checking an answer | Quoted passage | Opens the document at the passage; shows how figures were calculated; says when an answer has no source |
| Files | Text, PDF, Word; one at a time | Also Excel, CSV and zip; folders; background queue |
| Figures from tables | Model adds up what search found | Every row, in SQLite and Python |
| Knowing how it's used | Nothing recorded | Questions, time, tokens, outcomes, uploads, ratings |
| Conversations | Open to anyone with the id | Private to the browser that started them (with sign-in on) |
| Limits | One-second pause on a wrong password | Lockout, question rate, body and file sizes |
| Tests | 61 backend | 184 backend, 9 frontend, lint |

## Measured

All on Groq `openai/gpt-oss-120b`, one run per question.

| Check | Result |
|---|---|
| Retrieval eval (26 questions) | 26/26, unchanged |
| Answer eval, agent (31 questions) | 31/31, unchanged; mean tokens on unanswerable questions 12,855 → 8,674 |
| Accounts eval (12 questions, new) | 11/12; all 12 figures right, one answer without a citation |
| Bulk upload | 150 small files in batches: 70 ms a file, against 103 ms one at a time |
| CI | Backend, frontend and Docker (builds, starts, serves the app) pass |
| Browser | Five pages at 1440, 1024, 768 and 375 px and sign-in at 1440 and 375: no sideways scrolling, no console errors; citation preview works by keyboard |

The policy and accounts questions were written by the developer over fictional
documents. They show the app works as designed, not how it will do on your
documents. The answer eval ran before the note on unsourced answers was added;
that note doesn't change what the model is asked or how it answers.

## Decisions worth knowing

- **The model never does the sums.** It picks a table and a query; code
  computes. On questions about financial statements, the other calculating tools
  refuse until the statement tool has run, because a model left to choose once
  reported a profit of 0.00.
- **Nothing is forced to balance.** Accounts that can't be classified are listed
  and left out, and differences are shown.
- **Limits live in code, not in the prompt.** A prompt rule against
  over-searching had no effect when measured.
- **Remote images are blocked** in answers, so a malicious document can't make
  the model send data out through an image address.
- **Hash addresses** (`#/documents`) instead of a router package, because the API
  already uses `/documents`.

## Not done

| Item | Why |
|---|---|
| Individual accounts, single sign-on | Needs an identity provider |
| Per-document permissions | Needs individual accounts. Until then everyone signed in can search everything |
| Running with Claude | No Anthropic key; that path is tested only with simulated responses |
| Scanned PDFs, PDF tables without ruling lines, old `.xls` | Not read |
| Deleting old conversations automatically | Not built |
| Uploads surviving a restart | Files still queued are dropped; added ones stay |
| More than one server process | Limits and the queue are in memory |
| Real accounting exports; dropping a folder onto the page | Not tested |

## After delivery (14 December 2026)

A bulk test with 43 payroll files across eight departments
(`data/payroll_test`) showed that questions spanning many tables ran out of
steps. Fixed: tables with the same columns are totalled in one query, the last
step answers from what was found, search also matches on file names, and
citations with invisible characters are read. Results on Groq, one run each:
all-department totals and over-budget questions now correct (failed before);
the overtime reason is found; retrieval 26/26; accounts 11/12 (the miss passed
on two reruns). In one run, a payslip-versus-register answer quoted register
figures its query had not returned. *How this was calculated* shows the
query, so check it for figures that matter. Deployment steps are in
[DEPLOY.md](../DEPLOY.md).

## Before going live

1. Set `ASSISTANT_PASSWORD`, `ASSISTANT_ADMIN_PASSWORD` and `ASSISTANT_SECRET`,
   serve it over HTTPS and set `ASSISTANT_HTTPS_ONLY=1`.
2. Add only documents that everyone signed in may read.
3. Decide whether questions and passages may go to your AI provider.
4. Try your own files and questions, and have an accountant check figures before
   they are used for tax, audit or filing.
5. Back up the `data` folder.
