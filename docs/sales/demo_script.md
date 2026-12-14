# Demo script (15 minutes)

Uses the fictional company Solvane Foods in
`data/payroll_test/payroll_documents` (43 files, eight departments) and the
policies in `data/eval_corpus`. The answers to every question are in
[payroll_test_questions.md](../../data/payroll_test/payroll_test_questions.md),
so you can check them live.

## Before the call

1. Start the app with a fresh data folder and sign up as "Solvane Foods".
2. In *Settings*, set a colour and upload a logo (the client's, if you have
   it, for a stronger demo).
3. On *Documents*, click *Add a folder* and choose `payroll_documents`; also
   add the files in `data/eval_corpus`. Wait until all are added.
4. On *Team*, create a group *HR*. On *Documents*, limit the Human Resources
   payroll register and the HR payslips to *HR*.
5. Invite a member (not in HR) and accept the link in a private window, so
   you have two people to show.
6. Ask each question below once, so you know the model's current answers and
   the AI service is awake.

## The demo

**1. The problem (1 minute).** "Your HR and finance people answer the same
questions every week, from files spread over shared drives. Staff can't find
the answer, or find an old version."

**2. A policy question (2 minutes).** As the member, ask *"How many days of
annual leave do full-time employees get?"*. Point at the marker beside the
answer and click it: the document opens at the passage. "Every answer shows
where it came from."

**3. A question it can't answer (1 minute).** Ask *"What is the bank account
number of employee SF-ENG-02?"*. It says it couldn't find it. "It doesn't
make things up to fill a gap."

**4. Figures across many files (3 minutes).** As the owner, ask *"What was
Solvane Foods' total gross pay for each department from July to September
2025, and the total for all eight departments?"*. Open *How this was
calculated*: the query ran over all eight registers, which came in as Excel,
CSV, Word and PDF. Then ask *"Which departments spent more than their payroll
budget, and by how much?"*.

**5. Who can read what (2 minutes).** As the member, ask about the Human
Resources payroll register. They get "couldn't find it": the file is limited to
HR. Show the *Who can read* setting on the *Documents* page.

**6. Bulk upload (1 minute).** On *Documents*, click *Add a folder*, choose a
folder of files, and watch them go from *Waiting* to *Added*.

**7. Admin view (2 minutes).** Dashboard: questions, answer times, AI usage,
ratings. Admin page: every question and upload. Team page: invite someone
live.

**8. Close (3 minutes).** Ask which documents they'd load first and who would
use it, and offer a pilot with their own files.

## If something goes wrong

- "The AI service has reached its usage limit": the AI provider's free plan
  ran out. Use a paid plan for demos.
- An answer looks wrong: open *How this was calculated* and show the query. Be
  open about it: "this is why every figure shows its working."
