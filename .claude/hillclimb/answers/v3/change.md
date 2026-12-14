Agent: at most 3 rounds of searching or reading per question, enforced by the
tools, and a prompt line telling the model to answer once they are used.

Why: v1 spent 7 tool calls and ~12.9K tokens on every unanswerable question,
and a prompt-only rule (v2) changed nothing.

Command: python evaluation/run_answer_eval.py --variant v3 --app chat --concurrency 1

Result (10 December 2026, Groq openai/gpt-oss-120b): kept. 31/31 (v1: 31/31).
Unanswerable: 8,674 tokens and 4.4 tool calls on average (v1: 12,855 and 7).
Answerable: 1,840 tokens (v1: 1,894). One run per case.
