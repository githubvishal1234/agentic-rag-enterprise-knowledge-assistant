# Enterprise Knowledge Assistant

**Your company's documents answer your staff's questions, with the source
for every answer.**

Staff ask in plain language: "How many days of leave do I get?", "What did we
spend on rent this quarter?", "Which departments went over their payroll
budget?". The assistant answers only from the company's own documents. Each
sentence links to the passage it came from, and figures show how they were
calculated.

## Who it's for

Companies of 10 to 500 people whose policies, handbooks, ledgers and payroll
sit in shared folders, and whose HR, finance and operations teams answer the
same questions every week.

## What it does

| | |
|---|---|
| **Answers with sources** | Every answer quotes the passages it used. A click opens the document at that passage. When an answer has no source, it says so. |
| **Exact figures** | Totals, averages, balance sheets, profit and loss, and ratios from Excel, CSV, Word and PDF tables. The sums run over every row in a database, never in the AI model, and the working is shown. |
| **Says when it doesn't know** | Questions the documents don't cover get "I couldn't find this", not a guess. |
| **Bulk upload** | Whole folders or a `.zip` of PDFs, Word, Excel, CSV and text files, read in the background. |
| **Your company's own space** | Each client company's documents, search index, conversations and logs are stored separately from every other company's. |
| **Who can read what** | Groups such as HR or Finance; sensitive files limited to them. Nobody else can find them, preview them, or get answers from them. |
| **Personal accounts** | Each person signs in with their own email. Owners, admins and members; invitation links; access removed immediately. |
| **Your brand** | Company name, colour and logo. |
| **See how it's used** | A dashboard of questions, answer times, AI usage and ratings; admins see every question and upload. |
| **Your data, your call** | Owners download everything as one file or delete the company for good. |
| **Plans** | Limits on people, documents and questions a month, set per company by the provider. |
| **Accountability** | A history of who changed what; conversations deleted after a period the company chooses. |
| **Flags doubtful figures** | An amount in an answer that nothing looked up supports is marked for checking. |

## Measured on test documents

These are results on fictional test documents, written by the developer. They
show the product works as designed, not how it will do on your documents.

| Test | Result |
|---|---|
| Finding the right passage (26 policy questions) | 26 of 26 |
| Correct, sourced answers (31 policy questions, including 5 with no answer in the documents) | 31 of 31 |
| Accounts questions on two companies' ledgers and trial balances (12) | 11 of 12 passed; all 12 had the right figures |
| Payroll across 8 departments' registers (43 files) | Totals by department and over-budget departments correct |
| Separation between companies and between groups | Automated tests on every route and AI tool |

## How it runs

- A web app used in the browser on desktop, tablet and phone.
- Hosted by us, or installed on the client's own server (Docker).
- Works with Claude, OpenAI, Google Gemini, Groq, or a local model through
  Ollama. With a hosted model, questions and the passages found are sent to
  that provider.

## Not included yet

Single sign-on (Microsoft or Google), online payments, reading scanned PDFs,
and connecting to SharePoint or Google Drive. Documents are uploaded, not
synced. Emails need an email provider's settings; without them, admins send
invitation and reset links themselves.
