from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.models.document import Document
from app.services.table_extractor import (
    cell_text,
    docx_tables,
    extract_tables,
    table_text,
)


def load_txt(path: Path) -> list[Document]:
    """Load a TXT document."""

    text = path.read_text(encoding="utf-8")

    return [
        Document(
            page_content=text,
            metadata={
                "source": path.name,
                "file_type": "txt",
            },
        )
    ]


def load_pdf(path: Path) -> list[Document]:
    """Load a PDF document page by page."""

    reader = PdfReader(str(path))

    documents = []

    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""

        if text.strip():
            documents.append(
                Document(
                    page_content=text,
                    metadata={
                        "source": path.name,
                        "file_type": "pdf",
                        "page": page_number,
                    },
                )
            )

    return documents


def load_docx(path: Path) -> list[Document]:
    """Load a DOCX document."""

    docx = DocxDocument(str(path))

    paragraphs = []

    for paragraph in docx.paragraphs:
        if paragraph.text.strip():
            paragraphs.append(paragraph.text)

    text = "\n".join(paragraphs)

    documents = [
        Document(
            page_content=text,
            metadata={
                "source": path.name,
                "file_type": "docx",
            },
        )
    ]

    numeric = {table.label: table for table in docx_tables(path)}

    for number, table in enumerate(docx.tables, start=1):
        label = f"Table {number}"
        documents.append(
            Document(
                page_content=table_text(numeric[label])
                if label in numeric
                else "\n".join(
                    " | ".join(cell_text(cell.text) for cell in row.cells)
                    for row in table.rows
                ),
                metadata={
                    "source": path.name,
                    "file_type": "docx",
                    "sheet": label,
                },
            )
        )

    return documents


def load_spreadsheet(path: Path) -> list[Document]:
    """Load a CSV or Excel file, one document per sheet."""

    texts = {table.label: table_text(table) for table in extract_tables(str(path))}

    if path.suffix.lower() == ".xlsx":
        # Sheets without numbers are still worth searching.
        from openpyxl import load_workbook

        for sheet in load_workbook(path, data_only=True).worksheets:
            texts.setdefault(sheet.title, "\n".join(
                " | ".join(cell_text(c) for c in row if c is not None)
                for row in sheet.iter_rows(values_only=True)
            ))
    elif not texts:
        texts[path.stem] = path.read_text(encoding="utf-8-sig", errors="replace")

    return [
        Document(
            page_content=text,
            metadata={
                "source": path.name,
                "file_type": path.suffix.lower().lstrip("."),
                "sheet": label,
            },
        )
        for label, text in texts.items()
    ]


def load_document(file_path: str) -> list[Document]:
    """Load a supported document."""

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    extension = path.suffix.lower()

    if extension == ".txt":
        return load_txt(path)

    if extension == ".pdf":
        return load_pdf(path)

    if extension == ".docx":
        return load_docx(path)

    if extension in {".csv", ".xlsx"}:
        return load_spreadsheet(path)

    raise ValueError(
        f"Unsupported file type: {extension}. "
        "Supported types: .txt, .pdf, .docx, .csv, .xlsx"
    )