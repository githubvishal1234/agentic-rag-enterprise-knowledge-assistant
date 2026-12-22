r"""The agent: a LangGraph loop over a LangChain chat model with tools.

    START -> model --(tool calls)--> tools -> model ... --(answer)--> END
                   \--(too many rounds)--> give_up -> END

The model decides which tool to call (search, read a document, list
documents, calculate), how many times, and when it has enough to answer.
"""

import ast
import math
import operator
import re
import statistics
from threading import Lock
from typing import Annotated, Literal

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    message_chunk_to_message,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import InjectedState, ToolNode

from app.rag import llm
from app.rag.figures import unchecked_figures
from app.services import accounting
from app.services.activity import answer_status
from app.services.table_store import TableStore, describe
from app.services.vector_store import FaissVectorStore

SYSTEM_PROMPT = (
    "You are an enterprise knowledge assistant. Answer employee questions "
    "using only what your tools return from the company documents. Search "
    "before answering any question about company policy; for questions with "
    "several parts, search for each part. Use read_document when a search "
    "result is cut off or you need the surrounding section, and calculate "
    "for any arithmetic. If the documents do not contain the answer, say that "
    "you could not find it in the documents. Keep answers concise."
)

# Added only when the knowledge base contains tables with numbers.
TABLE_PROMPT = (
    " Some documents contain tables such as ledgers and accounts. Any total, "
    "count, average, comparison, ranking or other figure from a table must "
    "come from query_table, never from adding up passages, which show only "
    "part of a table. Call list_tables first. For a balance sheet, profit and "
    "loss or trial balance, use financial_statement and present its figures "
    "unchanged as a markdown table. Always pass on every WARNING and any note "
    "that affects the figure. Documents may belong to different companies or "
    "years: choose the table whose file name or title matches the question, "
    "never mix them, and name the document in the answer. If it is unclear "
    "which one is meant, ask. For a figure across several tables with the "
    "same columns, such as one register per department, write one query that "
    "combines them with UNION ALL instead of one query per table. Never add a currency the data does not state. For ratios or growth, get the inputs from these tools and then "
    "use calculate. Cite the key given with each tool's result."
)

# Tool rounds allowed per question. Well under LangGraph's 25-step limit,
# which would otherwise stop the graph on an unanswered tool call and leave
# the saved conversation invalid for every later request.
MAX_TOOL_ROUNDS = 6

# Questions whose figures must come from financial_statement. Models left to
# choose sometimes improvise one in SQL and get it wrong, so until it has run
# the other calculating tools refuse. (tool_choice can't do this: Groq rejects
# the whole request when the model picks another tool.)
STATEMENT_QUESTION = re.compile(
    r"balance[- ]?sheet|profit (and|&|or) loss|\bp\s?&\s?l\b|income statement|trial balance|"
    r"(net|total|overall) (profit|loss|income|earnings)|profit margin|net margin|net worth|"
    r"(current|debt[- ]to[- ]equity|debt[- ]equity) ratio|total (assets|liabilities|equity|expenses|income|revenue)|"
    r"(how much|what) (profit|loss)|profitab|working capital",
    re.I,
)

STATEMENT_PROMPT = (
    " The current question needs figures from financial_statement: call "
    "list_tables, then financial_statement with the table that matches the "
    "question, before anything else. If no table fits, say so."
)
STATEMENT_FIRST = "Call financial_statement first (it also returns totals and ratios), then use this if more is needed."

# Rounds of searching or reading allowed per question. Left alone, models keep
# rewording a search for something the documents don't contain; telling them
# not to (eval v2) changed nothing, so the tools themselves stop.
MAX_LOOKUP_ROUNDS = 3
LOOKUPS = {"search_documents", "read_document"}
LOOKUPS_USED = (
    "No more lookups for this question. Answer now from the passages you have; "
    "if they don't contain the answer, say you could not find it in the documents."
)

# Added to the prompt once the lookups or most rounds are used.
WRAP_UP_AFTER = 4
WRAP_UP_PROMPT = (
    " You have used most of your lookups for this question. Do not call any "
    "more tools. Answer now from the results you have; if they do not contain "
    "the answer, say that you could not find it in the documents."
)

# With tables, "no more tools" makes the model answer from half a table: it was
# told so after seeing 5 of 17 rows, and gave August's figures as September's.
TABLE_WRAP_UP_PROMPT = (
    " You have used most of your steps for this question. Do not search or "
    "read documents again. If the answer needs a table row you have not "
    "looked up, or a total you have not computed, get it now with one "
    "query_table call; otherwise answer from the results you have. If they do "
    "not contain the answer, say that you could not find it in the documents."
)

# The last round offers no tools, so the model answers from what it found
# instead of the work being thrown away.
FINAL_ROUND_PROMPT = (
    " This is your last step and no tools are available. Answer from the "
    "results above, and say plainly which parts of the question you could "
    "not check."
)

GAVE_UP_ANSWER = (
    "I couldn't finish looking this up. Try asking a narrower question."
)
NO_ANSWER = "I couldn't produce an answer to that. Try rephrasing the question."

READ_LIMIT = 5  # chunks per read_document call

# calculate(): the arithmetic it accepts, nothing else.
OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}
CONSTANTS = {"pi": math.pi, "e": math.e}


def npv(rate, *flows):
    """Net present value of cash flows at the end of periods 1, 2, ..."""
    return sum(flow / (1 + rate) ** period for period, flow in enumerate(flows, start=1))


def pmt(rate, periods, principal):
    """Equal payment per period that repays a loan."""
    if rate == 0:
        return principal / periods
    return principal * rate / (1 - (1 + rate) ** -periods)


FUNCTIONS = {
    "abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt,
    "ln": math.log, "log": math.log, "log10": math.log10, "exp": math.exp,
    "ceil": math.ceil, "floor": math.floor, "npv": npv, "pmt": pmt,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "radians": math.radians,
    "sum": lambda *n: math.fsum(n), "avg": lambda *n: statistics.mean(n),
    "mean": lambda *n: statistics.mean(n), "median": lambda *n: statistics.median(n),
    "stdev": lambda *n: statistics.stdev(n), "variance": lambda *n: statistics.variance(n),
}


def evaluate(expression: str) -> float:
    """Safely evaluate arithmetic and FUNCTIONS on numbers."""

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](walk(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow):
                # Growth over many periods is fine (1.01 ** 120); whole-number
                # towers that would fill the memory aren't.
                if abs(right) > 10:
                    if abs(right) > 1000 or abs(left) > 1.9:
                        raise ValueError("exponent too large")
                    left = float(left)
            result = OPERATORS[type(node.op)](left, right)
            if isinstance(result, complex) or abs(result) > 1e100:
                raise ValueError("the result is out of range")
            return result
        if isinstance(node, ast.Name) and node.id in CONSTANTS:
            return CONSTANTS[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id in FUNCTIONS:
                return FUNCTIONS[node.func.id](*(walk(arg) for arg in node.args))
        raise ValueError(
            "only numbers, + - * / // % ** ( ) and these functions are allowed: " + ", ".join(FUNCTIONS)
        )

    # Commas are thousands separators, except between a function's arguments.
    if not re.search(r"[a-z]\w*\s*\(", expression, re.I):
        expression = expression.replace(",", "")
    # People and models write 2^3 for a power.
    expression = expression.replace("^", "**")
    return walk(ast.parse(expression.strip(), mode="eval"))


def as_chunk(document) -> dict:
    return {"text": document.page_content, "metadata": document.metadata}


def table_chunk(store: FaissVectorStore, table: dict) -> dict | None:
    """The passage that introduces a table, which answers from it cite."""

    for document in store.documents:
        meta = document.metadata
        if meta["source"] == table["source"] and (
            meta.get("sheet") == table["label"]
            or (table["page"] and meta.get("page") == table["page"])
        ):
            return as_chunk(document)
    # A document added before its tables were read: cite its first passage.
    return next((as_chunk(d) for d in store.documents if d.metadata["source"] == table["source"]), None)


def build_agent(
    store: FaissVectorStore,
    store_lock: Lock,
    checkpointer=None,
    tables: TableStore | None = None,
):
    """Compile the agent graph.

    `tables` adds the tools for totals and financial statements.
    `checkpointer` stores conversations by thread_id; the default keeps them
    in memory only. The API passes a SqliteSaver so they survive restarts.
    """

    # Tools return (text for the model, chunks). The chunks are kept as the
    # ToolMessage artifact, which is how citations are resolved later.

    @tool(response_format="content_and_artifact")
    def search_documents(
        query: str, state: Annotated[dict, InjectedState], config: RunnableConfig
    ) -> tuple[str, list[dict]]:
        """Search the company documents (policies, handbooks) and return the
        most relevant passages. Use specific queries; search again with
        different wording if the results miss."""

        if rounds_used(state["messages"], LOOKUPS) > MAX_LOOKUP_ROUNDS:
            return LOOKUPS_USED, []

        with store_lock:
            chunks = store.hybrid_search(query, k=5, exclude=hidden_sources(config))

        if not chunks:
            return "No matching passages found.", []

        return llm.format_passages(chunks), chunks

    @tool(response_format="content_and_artifact")
    def read_document(
        source: str, state: Annotated[dict, InjectedState], config: RunnableConfig, start_chunk: int = 0
    ) -> tuple[str, list[dict]]:
        """Read consecutive passages of one document, starting at a chunk
        number, to see a whole section. `source` is the file name exactly as
        shown in search results or list_documents."""

        if rounds_used(state["messages"], LOOKUPS) > MAX_LOOKUP_ROUNDS:
            return LOOKUPS_USED, []

        hidden = hidden_sources(config)
        with store_lock:
            chunks = sorted(
                (as_chunk(d) for d in store.documents if d.metadata["source"] == source and source not in hidden),
                key=lambda chunk: chunk["metadata"]["chunk_id"],
            )

        if not chunks:
            raise ValueError(f"No document named {source!r}. Use list_documents.")

        selected = chunks[max(start_chunk, 0):max(start_chunk, 0) + READ_LIMIT]
        if not selected:
            raise ValueError(f"{source} has chunks 0 to {len(chunks) - 1}.")

        last = selected[-1]["metadata"]["chunk_id"]
        more = f" Continue with start_chunk={last + 1}." if last < len(chunks) - 1 else ""
        header = f"{source}: chunks {selected[0]['metadata']['chunk_id']} to {last} of {len(chunks)}.{more}"
        return f"{header}\n\n{llm.format_passages(selected)}", selected

    @tool
    def list_documents(config: RunnableConfig) -> str:
        """List the documents in the knowledge base with their chunk counts."""

        hidden = hidden_sources(config)
        with store_lock:
            counts = {}
            for document in store.documents:
                source = document.metadata["source"]
                if source not in hidden:
                    counts[source] = counts.get(source, 0) + 1

        if not counts:
            return "The knowledge base is empty."

        return "\n".join(f"{source} ({n} chunks)" for source, n in sorted(counts.items()))

    @tool(response_format="content_and_artifact")
    def calculate(expression: str, state: Annotated[dict, InjectedState]) -> tuple[str, dict]:
        """Evaluate an arithmetic expression, for example '22 - 7' or
        '280 * 3 + 95 * 4'. Use it for any arithmetic instead of computing
        in your head. Functions: round, min, max, sum, avg, median, stdev,
        sqrt, ln, log10, exp, npv(rate, flow1, ...), pmt(rate, periods,
        principal). Inside functions write numbers without thousands commas."""

        if tables is not None and tables.tables() and needs_statement(state["messages"]):
            raise ValueError(STATEMENT_FIRST)
        result = evaluate(expression)
        result = str(round(result, 6) if isinstance(result, float) else result)
        return result, {"chunks": [], "working": {
            "kind": "calculation", "expression": expression, "result": result,
        }}

    def cite(names: list[str]) -> tuple[str, list[dict]]:
        """How to present figures from the given tables, and the passages cited."""

        chunks = []
        with store_lock:
            for name in names:
                chunk = table_chunk(store, tables.get(name))
                if chunk and chunk not in chunks:
                    chunks.append(chunk)
        keys = " ".join(f"[{llm.citation_key(chunk['metadata'])}]" for chunk in chunks)
        how = f"Cite as: {keys}" if keys else ""
        if not any("Currency stated" in note for name in names for note in tables.get(name)["notes"]):
            how = f"Currency: not stated in the data. Show plain numbers, no currency name or symbol.\n{how}"
        return how.strip(), chunks

    def readable_tables(config: RunnableConfig) -> list[dict]:
        hidden = hidden_sources(config)
        return [table for table in tables.tables() if table["source"] not in hidden]

    def readable(name: str, config: RunnableConfig) -> dict:
        table = tables.get(name)
        if table["source"] in hidden_sources(config):
            raise ValueError(f"No table named {name!r}. Use list_tables.")
        return table

    @tool
    def list_tables(config: RunnableConfig) -> str:
        """List the tables found in the documents: table name, file, columns
        (as used in SQL), number of rows, and notes about the data."""

        found = readable_tables(config)
        shapes: dict[tuple, list[str]] = {}
        for table in found:
            shapes.setdefault(tuple(c["name"] for c in table["columns"]), []).append(table["name"])
        alike = [
            "Same columns, so one query can combine them with UNION ALL "
            f"(check they belong to the same company and period): {', '.join(names)}"
            for names in shapes.values() if len(names) > 1
        ]
        return "\n\n".join([
            *(
                f"{table['name']} (from {describe(table)}; {table['row_count']} rows)\n"
                + ", ".join(f"{c['name']} {c['type']}" for c in table["columns"])
                + "".join(f"\nNote: {note}" for note in table["notes"])
                for table in found
            ),
            *alike,
        ]) or "There are no tables."

    @tool(response_format="content_and_artifact")
    def query_table(
        sql: str, state: Annotated[dict, InjectedState], config: RunnableConfig
    ) -> tuple[str, dict]:
        """Run one read-only SQLite SELECT over the document tables, for exact
        totals, counts, averages, filters and groupings. Table and column
        names come from list_tables. Dates are text as YYYY-MM-DD. Match text
        loosely, e.g. account LIKE '%rent%', and check which rows matched.
        To use one row's figures, select that row with WHERE instead of
        listing rows. Shows at most 50 rows, so aggregate in SQL."""

        if needs_statement(state["messages"]):
            raise ValueError(STATEMENT_FIRST)
        hidden = {table["name"] for table in tables.tables()} - {table["name"] for table in readable_tables(config)}
        result = tables.query(sql, hidden)
        notes = [note for name in result["tables"] for note in tables.get(name)["notes"]]
        how, chunks = cite(result["tables"])
        sources = [describe(tables.get(name)) for name in result["tables"]]
        lines = [f"From {'; '.join(sources)}", " | ".join(result["columns"])]
        lines += [" | ".join("" if v is None else str(v) for v in row) for row in result["rows"]]
        if not result["rows"]:
            lines.append("(no rows matched)")
        shown, matched = len(result["rows"]), result["matched"]
        if matched is None or matched > shown:
            # Without this the model takes the rows it sees for all of them, and
            # gives a neighbouring row's figures for one it never looked up.
            missing = f"only {shown} of the {matched} rows this query matches" if matched else "not all the rows"
            lines.append(
                f"(These are {missing}. The others were NOT looked up: for a row that isn't here, "
                "query again with WHERE; never fill it in from these. For totals, aggregate in SQL.)"
            )
        lines += [f"Note: {note}" for note in notes]
        return "\n".join([*lines, how]).strip(), {"chunks": chunks, "working": {
            "kind": "query", "sql": sql, "columns": result["columns"], "rows": result["rows"],
            "truncated": result["truncated"], "matched": matched, "notes": notes, "sources": sources,
        }}

    @tool(response_format="content_and_artifact")
    def financial_statement(
        statement: Literal["balance_sheet", "profit_and_loss", "trial_balance"],
        table_names: list[str],
        config: RunnableConfig,
        start_date: str | None = None,
        end_date: str | None = None,
        account_types: dict[str, str] | None = None,
        combine_documents: bool = False,
    ) -> tuple[str, dict]:
        """Prepare a financial statement from ledger, journal or trial balance
        tables (names from list_tables). Dates are YYYY-MM-DD and optional; a
        balance sheet needs only end_date. account_types sets the type (asset,
        liability, equity, income, expense) of accounts that could not be
        classified, only when the user or a document states it.
        combine_documents adds up tables from different files, only when the
        user asks for that. The result includes common ratios."""

        chosen = [(readable(name, config), tables.rows(name)) for name in dict.fromkeys(table_names)]
        if not chosen:
            raise ValueError("Give at least one table name from list_tables.")
        if len({table["source"] for table, _ in chosen}) > 1 and not combine_documents:
            raise ValueError("These tables are from different documents. Use the one the question is about.")
        if statement == "balance_sheet" and start_date:
            raise ValueError("A balance sheet is at one date: give only end_date.")
        result = accounting.statement(statement, chosen, account_types, start_date, end_date)
        how, chunks = cite(list(dict.fromkeys(table_names)))
        sources = [describe(table) for table, _ in chosen]
        return f"From {'; '.join(sources)}\n{accounting.statement_text(result)}\n{how}".strip(), {
            "chunks": chunks, "working": {"kind": "statement", "sources": sources, **result},
        }

    document_tools = [search_documents, read_document, list_documents, calculate]
    tools = document_tools
    if tables is not None:
        tools = [*document_tools, list_tables, query_table, financial_statement]

    def call_model(state: MessagesState, config: RunnableConfig) -> dict:
        # Without tables the model gets the same prompt and tools as before.
        has_tables = tables is not None and bool(tables.tables())
        last_round = rounds_used(state["messages"]) >= MAX_TOOL_ROUNDS
        model = llm.get_chat_model()
        if not last_round:
            model = model.bind_tools(tools if has_tables else document_tools)
        prompt = SYSTEM_PROMPT + (TABLE_PROMPT if has_tables else "") + llm.CITATION_INSTRUCTIONS
        if has_tables and needs_statement(state["messages"]):
            prompt += STATEMENT_PROMPT
        if (
            rounds_used(state["messages"]) >= WRAP_UP_AFTER
            or rounds_used(state["messages"], LOOKUPS) >= MAX_LOOKUP_ROUNDS
        ):
            prompt += (
                FINAL_ROUND_PROMPT if last_round
                else TABLE_WRAP_UP_PROMPT if has_tables else WRAP_UP_PROMPT
            )
        messages = [SystemMessage(prompt), *state["messages"]]

        if config["configurable"].get("stream_text"):
            # Forward answer text as it is generated; graph.stream() callers
            # receive it in stream_mode "custom".
            write = get_stream_writer()
            response = None

            for chunk in model.stream(messages):
                response = chunk if response is None else response + chunk
                if chunk.text:
                    write({"type": "text", "delta": chunk.text})

            response = message_chunk_to_message(response)
        else:
            response = model.invoke(messages)

        # An empty reply (e.g. a declined request) would leave the turn
        # without an answer; give the user something to act on.
        if not response.tool_calls and not response.text.strip():
            response = AIMessage(NO_ANSWER)

        return {"messages": [response]}

    def give_up(state: MessagesState) -> dict:
        # Answer the pending tool calls, then end the turn with a reply, so
        # the history stays valid and the conversation can continue.
        pending = [
            ToolMessage(
                "Stopped: too many tool calls for one question.",
                tool_call_id=call["id"],
                status="error",
            )
            for call in state["messages"][-1].tool_calls
        ]
        return {"messages": [*pending, AIMessage(GAVE_UP_ANSWER)]}

    def next_step(state: MessagesState) -> str:
        messages = state["messages"]

        if not getattr(messages[-1], "tool_calls", None):
            return END

        return "tools" if rounds_used(messages) <= MAX_TOOL_ROUNDS else "give_up"

    graph = StateGraph(MessagesState)
    graph.add_node("model", call_model)
    # Runs all of a turn's tool calls; a failing tool becomes an error
    # message the model can read and recover from.
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_node("give_up", give_up)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", next_step, ["tools", "give_up", END])
    graph.add_edge("tools", "model")
    graph.add_edge("give_up", END)

    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def hidden_sources(config: RunnableConfig | None) -> frozenset[str]:
    """Documents the person asking may not read (set per request by the API)."""

    return frozenset((config or {}).get("configurable", {}).get("hidden_sources", ()))


def last_question(messages: list[BaseMessage]) -> int:
    return max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))


def rounds_used(messages: list[BaseMessage], names: set[str] | None = None) -> int:
    """Rounds of tool calls since the question, or of calls to these tools."""

    turn = messages[last_question(messages):]
    return sum(
        1 for m in turn
        if isinstance(m, AIMessage) and any(names is None or call["name"] in names for call in m.tool_calls)
    )


def needs_statement(messages: list[BaseMessage]) -> bool:
    """True while a question about financial statements has had no attempt
    with financial_statement. One attempt is enough: tables that don't fit
    shouldn't be a dead end."""

    turn = messages[last_question(messages):]
    return bool(STATEMENT_QUESTION.search(turn[0].text)) and not any(
        isinstance(m, ToolMessage) and m.name == "financial_statement" for m in turn
    )


def artifact_chunks(message: ToolMessage) -> list[dict]:
    artifact = message.artifact or []
    return artifact["chunks"] if isinstance(artifact, dict) else artifact


def cited_passages(messages: list[BaseMessage]) -> dict[str, dict]:
    """Every passage a tool returned in the conversation, by citation key."""

    passages = {}
    for message in messages:
        if isinstance(message, ToolMessage):
            for chunk in artifact_chunks(message):
                passages[llm.citation_key(chunk["metadata"])] = chunk
    return passages


def summarize_turn(messages: list[BaseMessage]) -> dict:
    """The latest turn's answer, citations, segments and tool calls."""

    turn = messages[last_question(messages):]

    tool_calls = [
        {"name": call["name"], "input": call["args"]}
        for message in turn
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]

    # The answer split where citations attach; each segment lists indexes
    # into `citations`, so a UI can place markers inline.
    answer, citations, segments = llm.parse_citations(
        messages[-1].text, cited_passages(messages)
    )

    return {
        "answer_id": messages[-1].id,
        "answer": answer,
        "segments": segments,
        "citations": citations,
        "tool_calls": tool_calls,
        # Models sometimes leave the citations out. Then the reader gets the
        # documents that were looked at, which is not the same as sources.
        "looked_at": [] if citations or answer_status(
            answer, 0, answer in (GAVE_UP_ANSWER, NO_ANSWER)
        ) != "answered" else looked_at(turn),
        # Amounts that match nothing the tools returned (or the questions):
        # made up or worked out in the model's head. The whole conversation
        # counts, because a follow-up may use what was looked up before.
        "unchecked_figures": unchecked_figures(
            answer, [m.text for m in messages if isinstance(m, (HumanMessage, ToolMessage))]
        ),
        # What was computed, so the figures can be checked.
        "workings": [
            message.artifact["working"]
            for message in turn
            if isinstance(message, ToolMessage) and isinstance(message.artifact, dict)
        ],
    }


def looked_at(turn: list[BaseMessage]) -> list[dict]:
    """One passage, the first returned, from each document used in a turn."""

    first = {}
    for message in turn:
        if isinstance(message, ToolMessage):
            for chunk in artifact_chunks(message):
                meta = chunk["metadata"]
                first.setdefault(meta["source"], {"source": meta["source"], "chunk_id": meta["chunk_id"]})
    return list(first.values())


def turn_usage(messages: list[BaseMessage]) -> dict:
    """Tokens used by the latest turn; None when the provider didn't report."""

    used = [
        m.usage_metadata for m in messages[last_question(messages):]
        if isinstance(m, AIMessage) and m.usage_metadata
    ]
    return {
        key: sum(usage[key] for usage in used) if used else None
        for key in ("input_tokens", "output_tokens")
    }


def conversation_turns(messages: list[BaseMessage]) -> list[dict]:
    """Summarize every completed turn: the question plus summarize_turn()."""

    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    turns = []

    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(messages)
        last = messages[end - 1]

        # Skip turns that never got a final answer (e.g. the LLM call failed).
        if not isinstance(last, AIMessage) or last.tool_calls:
            continue

        turns.append({"question": messages[start].text, **summarize_turn(messages[:end])})

    return turns
