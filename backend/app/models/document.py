# Documents and chunks are LangChain Documents: page_content + metadata.
import re
from pathlib import PurePath

from langchain_core.documents import Document

__all__ = ["Document", "search_text"]


def search_text(document: Document) -> str:
    """What search matches a chunk on: its text plus the file's name.

    A later chunk of "operations_payroll_notes.txt" may never say
    "Operations", so a search for it would otherwise miss that chunk.
    """

    name = re.sub(r"[\W_]+", " ", PurePath(document.metadata.get("source", "")).stem).strip()
    return f"{name}\n{document.page_content}" if name else document.page_content
