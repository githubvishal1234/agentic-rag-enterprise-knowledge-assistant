"""Amounts in an answer that nothing the assistant looked up supports.

Every amount in an answer should come from a passage, a table query or a
calculation. One that matches none of them was made up or worked out in the
model's head, so the reader is told to check it.

It can't tell when a real figure is put on the wrong row (say, July's pay
given as September's): that number does appear in what was looked up.
"""

import re

SPACE = "[ \u00a0\u2009\u202f]"  # space, no-break, thin and narrow no-break space
NUMBER = re.compile(
    rf"(?<![\w.])(?P<sign>[-−])?(?P<int>\d{{1,3}}(?:(?:,|{SPACE})\d{{2,3}})*(?:(?:,|{SPACE})\d{{3}})|\d+)"
    rf"(?P<dec>\.\d+)?(?!\d|,\d)(?P<pct>\s?%)?"
    r"(?:\s?(?P<scale>lakhs?|lacs?|crores?|cr\b|million|mn\b|billion|bn\b|thousand|k\b))?",
    re.I,
)
SCALES = {"lakh": 1e5, "lac": 1e5, "crore": 1e7, "cr": 1e7, "million": 1e6, "mn": 1e6,
          "billion": 1e9, "bn": 1e9, "thousand": 1e3, "k": 1e3}
# Dates and ids are not amounts: 2025-04-30, 30/04/2025, SF-SAL-02.
NOT_AMOUNTS = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b|\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")


def amounts(text: str) -> list[dict]:
    """Each number in the text: its value, the precision it is written to,
    whether it's a percentage, and how it was written."""

    found = []
    for match in NUMBER.finditer(NOT_AMOUNTS.sub(" ", text)):
        digits = re.sub(rf",|{SPACE}", "", match["int"])
        # "10 226 070" groups by three; "2025 2026" are two numbers.
        if re.search(SPACE, match["int"]) and not re.fullmatch(rf"\d{{1,3}}(?:{SPACE}\d{{3}})+", match["int"]):
            continue
        decimals = len(match["dec"]) - 1 if match["dec"] else 0
        scale = SCALES.get((match["scale"] or "").lower().rstrip("s"), 1)
        value = float(digits + (match["dec"] or "")) * (-1 if match["sign"] else 1)
        found.append({
            "value": value * scale,
            "tolerance": 0.5 * 10 ** -decimals * scale + 1e-9,
            "percent": bool(match["pct"]),
            "text": match.group(0).strip(),
            "plain": decimals == 0 and scale == 1 and not match["pct"],
        })
    return found


def worth_checking(amount: dict) -> bool:
    """Counts, days and years are left alone: too often worked out from
    the rows rather than quoted, and rarely the figure that matters."""

    value = abs(amount["value"])
    if amount["plain"] and (value < 100 or (1900 <= value <= 2100)):
        return False
    return True


def unchecked_figures(answer: str, looked_up: list[str]) -> list[str]:
    """Amounts in the answer that match nothing in `looked_up` (tool results
    and the question), to the precision the answer gives them."""

    known = [a["value"] for text in looked_up for a in amounts(text)]
    missing = []
    for amount in amounts(answer):
        if not worth_checking(amount):
            continue
        candidates = [amount["value"]] + ([amount["value"] / 100] if amount["percent"] else [])
        # Signs are compared loosely: a liability shown as a positive amount
        # is the same figure as its negative balance.
        if not any(abs(abs(c) - abs(k)) <= amount["tolerance"] * (0.01 if c is not amount["value"] else 1)
                   for c in candidates for k in known):
            if amount["text"] not in missing:
                missing.append(amount["text"])
    return missing
