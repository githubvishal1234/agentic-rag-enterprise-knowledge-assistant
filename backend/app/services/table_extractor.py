"""Read the tables in a document (CSV, Excel, Word, PDF) as clean, typed rows.

Ledgers exported from accounting software have title rows, subtotals, Indian
or Western digit grouping, "Dr"/"Cr" suffixes and brackets for negatives.
Everything that changes what a total means is recorded in the table's notes,
so it can be shown to the user rather than silently decided.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

TABLE_TYPES = {".csv", ".xlsx"}

# Summing a column that also contains its own total doubles the answer, so
# these rows are left out of the data.
# "Total assets" and the like are totals; a ledger called "Total Gas Ltd" isn't.
TOTAL_LABEL = re.compile(
    r"^\s*((grand|sub|net)[\s-]*)?totals?\s*"
    r"(amount|debits?|credits?|assets?|liabilit\w*|equity|capital|income|revenue|"
    r"expenses?|expenditure|costs?|sales|value|balance|for\b.*|of\b.*|and\b.*|&.*)?"
    r"(\s*(and|&)\s.*)?\s*[:=-]*\s*$|"
    r"^\s*(to\s+|by\s+)?(c/d|balance\s+c/[df]|closing\s+balance)\s*[:=-]*\s*$",
    re.I,
)
CURRENCY = re.compile(r"₹|\$|€|£|¥|\b(?:Rs\.?|INR|USD|EUR|GBP|AED)(?![A-Za-z])", re.I)
NUMBER = re.compile(r"^[+-]?(\d*|\d{1,3}(,\d{2,3})*,\d{3})(\.\d+)?$")
DATE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$")
DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %B %Y",
    "%b %d, %Y", "%B %d, %Y", "%Y-%m-%d %H:%M:%S",
)
BLANK = {"", "-", "--", "—", "–", "nil", "n/a", "na"}


@dataclass
class Table:
    source: str
    label: str  # sheet name, or "Table 2"
    columns: list[str]
    rows: list[list]  # str, float or None
    page: int | None = None
    notes: list[str] = field(default_factory=list)
    title: str = ""  # what stands above the table, e.g. the company and year

    @property
    def numeric(self) -> list[str]:
        return [
            name for i, name in enumerate(self.columns)
            if any(isinstance(row[i], float) for row in self.rows)
        ]


def parse_number(value) -> float | None:
    """'1,23,456.50', '₹ 500', '(250)', '250-', '1,200 Cr' -> number, else None.

    'Cr' amounts are negative and 'Dr' amounts positive.
    """

    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if not isinstance(value, str):
        return None

    text = CURRENCY.sub("", value).replace(" ", " ").replace("−", "-").strip()
    sign = 1

    if match := re.search(r"\s*\b(dr|cr)\.?$", text, re.I):
        sign = -1 if match.group(1).lower() == "cr" else 1
        text = text[:match.start()].strip()
    if text.startswith("(") and text.endswith(")"):
        sign, text = -sign, text[1:-1].strip()
    elif text.endswith("-"):
        sign, text = -sign, text[:-1].strip()

    text = re.sub(r"^([+-])\s+", r"\1", text)
    if not re.search(r"\d", text):
        return None
    if text.endswith("%") and NUMBER.match(text[:-1].strip()):
        return sign * float(text[:-1].strip().replace(",", "")) / 100
    if not NUMBER.match(text):
        return None
    return sign * float(text.replace(",", ""))


def is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in BLANK)


def is_date(value) -> bool:
    if isinstance(value, (datetime, date)):
        return True
    return isinstance(value, str) and bool(DATE.match(value.strip()) or parse_named_date(value))


def is_year(value) -> bool:
    number = parse_number(value)
    return number is not None and number.is_integer() and 1900 <= number <= 2100


def parse_named_date(text: str) -> str | None:
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return None


def column_dates(values: list, name: str, notes: list[str]) -> list:
    """A column of dates as ISO text, deciding once for the whole column
    whether 03/04 is 3 April or March 4."""

    parts = [m.groups() for v in values if isinstance(v, str) and (m := DATE.match(v.strip()))]
    month_first = any(int(b) > 12 for _, b, _ in parts) and not any(int(a) > 12 for a, _, _ in parts)
    if parts and not any(int(a) > 12 or int(b) > 12 for a, b, _ in parts):
        notes.append(f"Dates in '{name}' could be day/month or month/day; read as day/month.")

    def convert(value):
        if is_blank(value):
            return None
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        text = str(value).strip()
        if match := DATE.match(text):
            first, second, year = match.groups()
            day, month = (second, first) if month_first else (first, second)
            full_year = int(year) + (2000 if len(year) == 2 else 0)
            try:
                return date(full_year, int(month), int(day)).isoformat()
            except ValueError:
                return text
        return parse_named_date(text) or text

    return [convert(value) for value in values]


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return re.sub(r"\s+", " ", str(value)).strip()


def find_header(rows: list[list]) -> int | None:
    """The first of the top rows that is mostly filled with text labels."""

    width = max((sum(not is_blank(c) for c in row) for row in rows), default=0)
    for index, row in enumerate(rows[:25]):
        filled = [c for c in row if not is_blank(c)]
        if len(filled) < 2 or len(filled) < width * 0.6:
            continue
        # "Particulars | 2024 | 2023" is a header; other numbers mean the data
        # has started without one.
        starts_with_text = isinstance(filled[0], str) and parse_number(filled[0]) is None and not is_date(filled[0])
        if any(
            (parse_number(c) is not None and not is_year(c) or is_date(c)) and not (starts_with_text and is_date(c))
            for c in filled
        ) or not starts_with_text:
            return None
        return index
    return None


def clean_table(raw: list[list], source: str, label: str, page: int | None = None) -> Table | None:
    """Typed rows under clean column names, or None if this isn't a table
    with numbers in it."""

    raw = [list(row) for row in raw if any(not is_blank(c) for c in row)]
    start = find_header(raw)
    if start is None or len(raw) < start + 2:
        return None

    notes: list[str] = []
    width = max(len(row) for row in raw)
    raw = [row + [None] * (width - len(row)) for row in raw]
    header, body = raw[start], raw[start + 1:]
    title = ", ".join(
        dict.fromkeys(cell_text(c) for row in raw[:start] for c in row if not is_blank(c))
    )[:200]

    # Keep columns that have a name or any data.
    used = [
        i for i in range(width)
        if not is_blank(header[i]) or any(not is_blank(row[i]) for row in body)
    ]
    names: list[str] = []
    for i in used:
        name = cell_text(header[i]) or f"Column {i + 1}"
        base, n = name, 2
        while name.lower() in (other.lower() for other in names):
            name, n = f"{base} {n}", n + 1
        names.append(name)
    body = [[row[i] for i in used] for row in body]

    # Repeated header rows (one per printed page).
    labels = [cell_text(header[i]).lower() for i in used]
    body = [row for row in body if [cell_text(c).lower() for c in row] != labels]

    kept, totals = [], 0
    for row in body:
        first = next((c for c in row if isinstance(c, str) and not is_blank(c) and not is_date(c)
                      and parse_number(c) is None), "")
        if TOTAL_LABEL.match(first):
            totals += 1
        else:
            kept.append(row)
    if totals:
        notes.append(
            f"{totals} total or closing-balance row{'s' if totals > 1 else ''} in the file "
            "left out of the data so amounts aren't counted twice."
        )
    if not kept:
        return None

    columns = list(zip(*kept))
    converted = []
    for name, values in zip(names, columns):
        present = [v for v in values if not is_blank(v)]
        numbers = [parse_number(v) for v in present]
        good = sum(n is not None for n in numbers)
        # Codes such as 00123 are labels, not amounts.
        is_code = re.search(r"\b(code|no|number|id|phone|mobile|pin|gstin)\.?$|^(invoice|voucher|ref|reference)$", name, re.I) or any(
            isinstance(v, str) and re.match(r"^0\d+$", v.strip()) for v in present
        )
        if present and sum(is_date(v) for v in present) >= len(present) * 0.8:
            converted.append(column_dates(values, name, notes))
        elif present and not is_code and good >= len(present) * 0.8:
            if good < len(present):
                notes.append(f"{len(present) - good} value(s) in '{name}' aren't numbers and are not included in totals.")
            symbols = {m.group().upper().rstrip(".") for v in present if isinstance(v, str) for m in CURRENCY.finditer(v)}
            symbols = {"₹" if s in ("RS", "INR") else s for s in symbols}
            if len(symbols) > 1:
                notes.append(f"'{name}' mixes currencies ({', '.join(sorted(symbols))}); totals add them without conversion.")
            converted.append([None if is_blank(v) else parse_number(v) for v in values])
        else:
            converted.append([
                None if is_blank(v) else v.isoformat() if isinstance(v, (datetime, date, time)) else cell_text(v)
                for v in values
            ])

    stated = CURRENCY.findall(" ".join([title, *names])) or CURRENCY.findall(
        " ".join(c for row in kept for c in row if isinstance(c, str))
    )
    if stated:
        notes.append(f"Currency stated in the data: {', '.join(dict.fromkeys(s.rstrip('.') for s in stated))}.")
    table = Table(source, label, names, [list(row) for row in zip(*converted)], page, notes, title)
    return table if table.numeric else None


def csv_tables(path: Path) -> list[Table]:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    table = clean_table(list(csv.reader(io.StringIO(text), dialect)), path.name, path.stem)
    return [table] if table else []


def xlsx_tables(path: Path) -> list[Table]:
    from openpyxl import load_workbook

    values = load_workbook(path, data_only=True)
    formulas = load_workbook(path)
    tables = []

    for sheet in values.worksheets:
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        table = clean_table(rows, path.name, sheet.title)
        if table is None:
            continue
        if sheet.sheet_state != "visible":
            table.notes.append("This sheet is hidden in the workbook.")
        # Excel stores each formula's last result; files written by scripts may not.
        missing = sum(
            isinstance(formula, str) and formula.startswith("=") and value is None
            for row, source in zip(rows, formulas[sheet.title].iter_rows(values_only=True))
            for value, formula in zip(row, source)
        )
        if missing:
            table.notes.append(
                f"{missing} formula cell(s) have no saved result and count as empty. "
                "Open and save the file in Excel, then add it again."
            )
        tables.append(table)

    return tables


def docx_tables(path: Path) -> list[Table]:
    from docx import Document

    tables = []
    for number, table in enumerate(Document(str(path)).tables, start=1):
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        if cleaned := clean_table(rows, path.name, f"Table {number}"):
            tables.append(cleaned)
    return tables


def pdf_tables(path: Path) -> list[Table]:
    """Tables drawn with lines. A PDF stores positions, not tables, so ones
    without ruling lines stay as text only: guessed columns give wrong sums."""

    import pdfplumber

    raw: list[tuple[int, list[list]]] = []
    headings: dict[int, str] = {}
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            headings[page.page_number] = next(
                (line.strip() for line in (page.extract_text() or "").splitlines() if line.strip()), ""
            )[:200]
            for index, rows in enumerate(page.extract_tables()):
                rows = [[cell_text(c) for c in row] for row in rows]
                previous = raw[-1] if raw else None
                # A table continued from the page before.
                if (
                    previous and index == 0 and rows
                    and previous[0] < page.page_number
                    and len(previous[1][0]) == len(rows[0])
                    and (rows[0] == previous[1][0] or find_header(rows) is None)
                ):
                    previous[1].extend(rows)
                else:
                    raw.append((page.page_number, rows))

    tables = []
    for number, (page_number, rows) in enumerate(raw, start=1):
        if cleaned := clean_table(rows, path.name, f"Table {number}", page_number):
            cleaned.title = cleaned.title or headings[page_number]
            tables.append(cleaned)
    return tables


def extract_tables(file_path: str) -> list[Table]:
    path = Path(file_path)
    reader = {
        ".csv": csv_tables, ".xlsx": xlsx_tables, ".docx": docx_tables, ".pdf": pdf_tables,
    }.get(path.suffix.lower())
    return reader(path) if reader else []


def table_text(table: Table, limit: int = 200) -> str:
    """The table as text for search and preview: each row carries its column
    names, so a passage makes sense on its own.

    ponytail: the first `limit` rows; totals always use every row through the
    table store. Raise it if people need to search old rows by wording.
    """

    def show(value):
        return f"{value:,.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)

    lines = [
        *([table.title] if table.title else []),
        f"{table.label}: {len(table.rows)} rows. Columns: {', '.join(table.columns)}.",
        *table.notes,
        *([] if any("Currency stated" in note for note in table.notes) else ["Currency: not stated."]),
        "",
        *(
            " | ".join(f"{name}: {show(v)}" for name, v in zip(table.columns, row) if v is not None)
            for row in table.rows[:limit]
        ),
    ]
    if len(table.rows) > limit:
        lines.append(f"({len(table.rows) - limit} more rows are included in calculations.)")
    return "\n".join(lines)
