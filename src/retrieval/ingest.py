"""Document loading and chunking utilities for PDF, Markdown, TXT, and CSV files."""

from __future__ import annotations

import csv
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt", ".csv"}


def _read_pdf(path: Path) -> list[Document]:
    reader = PdfReader(str(path))
    docs: list[Document] = []
    for page_num, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            docs.append(
                Document(
                    page_content=text,
                    metadata={
                        "source": path.name,
                        "file_path": str(path),
                        "page": page_num,
                        "file_type": "pdf",
                    },
                )
            )
    return docs


def _read_text(path: Path) -> list[Document]:
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    if not text:
        return []
    return [
        Document(
            page_content=text,
            metadata={
                "source": path.name,
                "file_path": str(path),
                "page": 1,
                "file_type": path.suffix.lstrip("."),
            },
        )
    ]


def _read_csv(path: Path) -> list[Document]:
    rows: list[str] = []
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=1):
            formatted = ", ".join(f"{k}: {v}" for k, v in row.items() if v is not None)
            if formatted:
                rows.append(f"Row {idx}: {formatted}")
    if not rows:
        return []
    return [
        Document(
            page_content="\n".join(rows),
            metadata={
                "source": path.name,
                "file_path": str(path),
                "page": 1,
                "file_type": "csv",
            },
        )
    ]


def load_file(path: Path) -> list[Document]:
    """Load a single supported document into LangChain Document objects."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix in {".md", ".txt"}:
        return _read_text(path)
    if suffix == ".csv":
        return _read_csv(path)
    raise ValueError(f"Unsupported file type: {path.suffix}")


def split_documents(
    documents: list[Document],
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[Document]:
    """Split documents into overlapping chunks with deterministic chunk_id metadata."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(documents)
    per_source_counter: dict[str, int] = {}
    for chunk in chunks:
        source = str(chunk.metadata.get("source", "unknown"))
        page = chunk.metadata.get("page", 1)
        idx = per_source_counter.get(source, 0)
        per_source_counter[source] = idx + 1
        chunk.metadata["chunk_index"] = idx
        chunk.metadata["chunk_id"] = f"{source}::p{page}::c{idx}"
    return chunks


def load_and_split_file(
    path: Path | str,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[Document]:
    """Load a single file and return split chunks."""
    resolved = Path(path)
    raw_docs = load_file(resolved)
    return split_documents(raw_docs, chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def load_and_split_directory(
    directory: Path | str,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
) -> list[Document]:
    """Recursively load and split all supported documents inside a directory."""
    root = Path(directory)
    if not root.exists():
        return []

    raw_docs: list[Document] = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            raw_docs.extend(load_file(path))
    if not raw_docs:
        return []
    return split_documents(raw_docs, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
