"""Trial balance, profit and loss, and balance sheet from ledger tables.

All arithmetic uses Decimal. Nothing is forced to balance: accounts that
can't be classified and differences are reported, not hidden.
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

# Assets and liabilities due within a year, when there is no group column.
CURRENT_NAMES = {
    "asset": r"cash|bank|receivable|debtor|inventor|stock|prepaid|accrued|advance|input |tds",
    "liability": r"payable|creditor|outstanding|accrued|unearned|advance|overdraft|output |\bod\b",
}

TYPES = ("asset", "liability", "equity", "income", "expense")
ZERO = Decimal("0")

# Words in a type/group column.
TYPE_WORDS = [
    ("equity", r"equity|capital|reserves?|surplus"),
    ("liability", r"liabilit|payable|creditor|borrowing|overdraft|\bod\b|loans? \(liab|provision|duties"),
    ("asset", r"asset|receivable|debtor|bank|cash|stock-in-hand|inventory|investment|deposits?"),
    ("expense", r"expen|cost|purchase|cogs|overhead"),
    ("income", r"income|revenue|sales|turnover|gain"),
]

# Words in an account name, most specific first.
NAME_WORDS = [
    ("expense", r"interest on (capital|loan|overdraft|borrow)"),
    ("liability", r"payable|outstanding|accrued (?!income|interest rec)|unearned|deferred (revenue|income)|"
                  r"advances? from|received in advance|creditor|overdraft|provision for (?!dep|doubt|bad)|output (gst|vat|tax|cgst|sgst|igst)|"
                  r"\b(gst|vat|tds) (liab|output)|bonds?\b|debentures?\b"),
    ("asset", r"receivable|debtor|prepaid|accumulated dep|provision for dep|accrued income|(advances?|loans?) (given )?to\b|input (gst|vat|tax|cgst|sgst|igst)|"
              r"provision for (doubt|bad)|allowance for|tds rec|closing stock|deposit"),
    ("equity", r"capital(?! gain| work| expend)|retained|drawings?|dividends? (paid|declared)|reserves?\b|share premium|owner|equity|"
               r"surplus|profit (and|&) loss"),
    ("income", r"sales(?! (tax|commission|salar|expen|promotion))|revenue|income|turnover|service fees?|fees? (earned|received)|"
               r"(interest|rent|commission|discount|dividends?) (received|earned|income)|gain\b|return inward"),
    ("expense", r"expen|cost of|cogs|purchases?|opening stock|salar|wages|rent(al)?\b|utilit|electric|water\b|insurance|"
                r"depreciation|amorti[sz]|repairs?|maintenance|advertis|marketing|travel|convey|fuel|freight|carriage|"
                r"commission|discount|interest|bank charges|office supplies|supplies|stationery|printing|telephone|internet|"
                r"legal|professional|audit|bad debts?|tax\b|fees?\b|subscription|postage|training|staff|loss\b|donation|"
                r"returns? outward|promotion|charges|payroll"),
    ("liability", r"\bloans?\b|borrowing|mortgage|notes? payable"),
    ("asset", r"cash|bank|inventor|stock|furniture|fixtures?|machin|equipment|building|land\b|plant|vehicle|\bcar\b|computer|"
              r"goodwill|patent|investment|fixed assets?|property|premises|tools|software|motor"),
]


def classify(name: str, type_text: str | None = None) -> str | None:
    """The kind of account, from its type column if there is one, else its
    name; None when neither says."""

    for text, words in ((type_text, TYPE_WORDS), (name, NAME_WORDS)):
        if text:
            for kind, pattern in words:
                if re.search(pattern, text, re.I):
                    return kind
    return None


def find(columns: list[dict], *patterns: str, kind: str | None = None) -> str | None:
    for pattern in patterns:
        for column in columns:
            if kind and column["type"] != kind:
                continue
            if re.search(pattern, column["heading"], re.I):
                return column["name"]
    return None


def detect_columns(columns: list[dict], rows: list[dict]) -> dict:
    """Which column plays which part in a ledger or trial balance."""

    found = {
        "account": find(columns, r"account\s*(name|title|head)", r"ledger", r"^(gl\s*)?accounts?$", r"account(?!.*(code|no|number|type|id))",
                        r"particulars?", r"^head", r"^name$", r"description", kind="text"),
        "type": find(columns, r"(account|ledger)?\s*type$", r"^(primary |parent )?group", r"^(class|category|nature)", r"classification", kind="text"),
        "debit": find(columns, r"^debits?\b", r"^dr\b", r"\bdebits?\b", kind="number"),
        "credit": find(columns, r"^credits?\b", r"^cr\b", r"\bcredits?\b", kind="number"),
        "date": find(columns, r"\bdate\b", kind="text"),
    }
    if not (found["debit"] and found["credit"]):
        found["debit"] = found["credit"] = None
        found["amount"] = find(columns, r"closing balance", r"^(net )?(amount|balance)", r"amount|balance|value|total", kind="number")
        for column in columns:
            values = {str(r[column["name"]]).strip().lower().rstrip(".") for r in rows if r[column["name"]] is not None}
            if values and values <= {"dr", "cr", "debit", "credit"}:
                found["side"] = column["name"]
    if found["type"] == found["account"]:
        found["type"] = None
    return found


def money(value) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def read_accounts(tables: list[tuple[dict, list[dict]]], overrides: dict[str, str],
                  start: str | None, end: str | None) -> tuple[dict, list[str], list[str]]:
    """{account: {"debit", "credit", "type"}} warnings, and notes on how it was read."""

    accounts: dict[str, dict] = {}
    warnings: list[str] = []
    notes: list[str] = []
    for day in (start, end):
        if day:
            try:
                date.fromisoformat(day)
            except ValueError:
                raise ValueError("Dates must be written YYYY-MM-DD.")
    overrides = {name.strip().lower(): kind for name, kind in overrides.items()}
    for kind in overrides.values():
        if kind not in TYPES:
            raise ValueError(f"account_types values must be one of {', '.join(TYPES)}")

    for table, rows in tables:
        found = detect_columns(table["columns"], rows)
        if not found["account"]:
            raise ValueError(f"{table['name']} has no account, ledger or particulars column.")
        if not found["debit"] and not found.get("amount"):
            raise ValueError(f"{table['name']} has no debit/credit or amount/balance columns.")

        if (start or end) and not found["date"]:
            warnings.append(
                f"{table['name']} has no dates, so its figures are for the whole table, not the period asked for."
            )
        elif start or end:
            undated = sum(r[found["date"]] is None for r in rows)
            if undated:
                notes.append(f"{undated} rows without a date were left out of the period.")
            rows = [
                r for r in rows
                if r[found["date"]] and (not start or r[found["date"]] >= start) and (not end or r[found["date"]] <= end)
            ]

        notes += table["notes"]
        signed = False
        if not found["debit"] and not found.get("side"):
            amounts = [money(r[found["amount"]]) for r in rows]
            # Debits positive and credits negative add up to nothing.
            signed = any(a < 0 for a in amounts) and abs(sum(amounts, ZERO)) < Decimal("0.01")
            notes.append(
                f"{table['name']} has one amount column; read "
                + ("positive as debit and negative as credit." if signed
                   else "each amount as the normal balance of its account type.")
            )

        nameless = 0
        for row in rows:
            name = (row[found["account"]] or "").strip()
            if not name:
                nameless += any(isinstance(v, float) for v in row.values())
                continue
            type_text = row[found["type"]] if found["type"] else None
            entry = accounts.setdefault(name, {"debit": ZERO, "credit": ZERO, "type": None, "group": None})
            detected = classify(name, type_text)
            chosen = overrides.get(name.lower())
            if chosen and detected and chosen != detected:
                notes.append(f"'{name}' was counted as {chosen} on request; the records suggest {detected}.")
            entry["type"] = chosen or entry["type"] or detected
            entry["group"] = entry["group"] or type_text

            if found["debit"]:
                entry["debit"] += money(row[found["debit"]])
                entry["credit"] += money(row[found["credit"]])
                continue

            amount = money(row[found["amount"]])
            if found.get("side"):
                side = str(row[found["side"]] or "dr").lower()
                entry["credit" if side.startswith("cr") else "debit"] += amount
            elif signed:
                entry["debit" if amount >= 0 else "credit"] += abs(amount)
            else:
                entry["credit" if entry["type"] in ("liability", "equity", "income") else "debit"] += amount
        if nameless:
            notes.append(f"{nameless} rows with amounts but no account name were left out of {table['name']}.")

    return accounts, warnings, list(dict.fromkeys(notes))


def is_current(name: str, account: dict) -> bool:
    group = account["group"] or ""
    if re.search(r"non[- ]?current|fixed|long[- ]term", group, re.I):
        return False
    return bool(re.search(r"current", group, re.I) or re.search(CURRENT_NAMES[account["type"]], name, re.I))


def ratio(top: Decimal, bottom: Decimal) -> str:
    return f"{top / bottom:.2f}" if bottom else "not defined"


def show(amount: Decimal) -> str:
    text = f"{abs(amount):,.2f}"
    return f"({text})" if amount < 0 else text


def statement(kind: str, tables: list[tuple[dict, list[dict]]], overrides: dict[str, str] | None = None,
              start: str | None = None, end: str | None = None) -> dict:
    """{"title", "sections": [{"heading", "lines", "total_label", "total"}], "summary", "warnings", "notes"}."""

    accounts, warnings, notes = read_accounts(tables, overrides or {}, start, end)
    if not accounts:
        raise ValueError("There are no account rows for that period.")

    debit = sum((a["debit"] for a in accounts.values()), ZERO)
    credit = sum((a["credit"] for a in accounts.values()), ZERO)
    if any(not detect_columns(table["columns"], rows)["date"] for table, rows in tables):
        start = end = None  # don't title it with a period it doesn't cover
    period = f" ({start or 'start'} to {end or 'latest'})" if start or end else ""
    if debit != credit:
        warnings.append(
            f"Total debits {show(debit)} and credits {show(credit)} differ by {show(abs(debit - credit))}, "
            "so these records are incomplete or cover only some accounts."
        )

    if kind == "trial_balance":
        lines, total_dr, total_cr = [], ZERO, ZERO
        for name, account in sorted(accounts.items()):
            net = account["debit"] - account["credit"]
            total_dr += max(net, ZERO)
            total_cr += max(-net, ZERO)
            lines.append([name, show(net) if net > 0 else "", show(-net) if net < 0 else ""])
        return {
            "title": f"Trial balance{period}",
            "sections": [{
                "heading": "Account, debit, credit", "lines": lines,
                "total_label": "Total", "total": f"{show(total_dr)} debit, {show(total_cr)} credit",
            }],
            "summary": {"total_debit": show(total_dr), "total_credit": show(total_cr),
                        "balanced": total_dr == total_cr},
            "warnings": warnings, "notes": notes,
        }

    groups: dict[str | None, list] = defaultdict(list)
    for name, account in accounts.items():
        net = account["debit"] - account["credit"]
        # Shown on the side that is normal for the type.
        groups[account["type"]].append((name, net if account["type"] in ("asset", "expense", None) else -net))
    totals = {t: sum((amount for _, amount in groups[t]), ZERO) for t in (*TYPES, None)}
    profit = totals["income"] - totals["expense"]

    unknown = groups[None]
    if unknown:
        listing = ", ".join(f"{name} {show(amount)} {'Dr' if amount >= 0 else 'Cr'}" for name, amount in sorted(unknown)[:20])
        warnings.append(
            f"{len(unknown)} account(s) could not be classified and are NOT included: {listing}. "
            "Say what type each one is to include it."
        )

    def section(heading: str, kind_: str, total_label: str, extra: list | None = None) -> dict:
        lines = [[n, show(a)] for n, a in sorted(groups[kind_], key=lambda item: -abs(item[1]))]
        total = totals[kind_]
        for label, amount in extra or []:
            lines.append([label, show(amount)])
            total += amount
        return {"heading": heading, "lines": lines, "total_label": total_label, "total": show(total)}

    if kind == "profit_and_loss":
        return {
            "title": f"Profit and loss{period}",
            "sections": [
                section("Income", "income", "Total income"),
                section("Expenses", "expense", "Total expenses"),
            ],
            "summary": {
                "total_income": show(totals["income"]), "total_expenses": show(totals["expense"]),
                "net_profit" if profit >= 0 else "net_loss": show(abs(profit)),
                "net_margin_percent": ratio(profit * 100, totals["income"]),
            },
            "warnings": warnings, "notes": notes,
        }

    if kind == "balance_sheet":
        current = {
            kind_: sum((amount for name, amount in groups[kind_] if is_current(name, accounts[name])), ZERO)
            for kind_ in ("asset", "liability")
        }
        notes.append(
            "Current and non-current items were told apart by "
            + ("the group column." if any(a["group"] for a in accounts.values()) else "account names.")
        )
        claims = totals["liability"] + totals["equity"] + profit
        difference = totals["asset"] - claims
        if difference:
            warnings.append(
                f"The balance sheet does NOT balance: assets {show(totals['asset'])} against liabilities "
                f"and equity {show(claims)}, a difference of {show(difference)}."
            )
        return {
            "title": f"Balance sheet{f' as of {end}' if end else ''}",
            "sections": [
                section("Assets", "asset", "Total assets"),
                section("Liabilities", "liability", "Total liabilities"),
                section("Equity", "equity", "Total equity", [("Profit for the period" if profit >= 0 else "Loss for the period", profit)]),
            ],
            "summary": {
                "total_assets": show(totals["asset"]), "total_liabilities": show(totals["liability"]),
                "total_equity_including_profit": show(totals["equity"] + profit),
                "total_liabilities_and_equity": show(claims), "balanced": not difference,
                "current_assets": show(current["asset"]), "current_liabilities": show(current["liability"]),
                "current_ratio": ratio(current["asset"], current["liability"]),
                "debt_to_equity": ratio(totals["liability"], totals["equity"] + profit),
            },
            "warnings": warnings, "notes": notes,
        }

    raise ValueError("statement must be balance_sheet, profit_and_loss or trial_balance")


def statement_text(result: dict) -> str:
    parts = [result["title"]]
    parts += [f"WARNING: {warning}" for warning in result["warnings"]]
    for section in result["sections"]:
        parts.append(section["heading"])
        parts += ["  " + " | ".join(line) for line in section["lines"]]
        parts.append(f"  {section['total_label']}: {section['total']}")
    parts.append("Summary: " + ", ".join(f"{k}={v}" for k, v in result["summary"].items()))
    parts += [f"Note: {note}" for note in result["notes"]]
    return "\n".join(parts)
