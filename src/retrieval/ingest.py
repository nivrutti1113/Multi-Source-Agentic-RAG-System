"""Table-aware document loading and parent-child chunking for PDF, Markdown, TXT, and CSV files."""

from __future__ import annotations

import csv
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt", ".csv"}


def _format_table_markdown(table: list[list[str | None]]) -> str:
    """Convert extracted pdfplumber table rows into a clean Markdown table."""
    cleaned_rows: list[list[str]] = []
    for row in table:
        cells = [
            " ".join(str(cell or "").split()).replace("|", "/")
            for cell in row
        ]
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""
    col_count = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(padded[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, sep, *body])


def _read_pdf(path: Path) -> list[Document]:
    """Extract PDF page text and structured tables using pdfplumber with pypdf fallback."""
    docs: list[Document] = []
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            for page_num, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                tables = page.extract_tables() or []
                table_blocks = [
                    md for tbl in tables if (md := _format_table_markdown(tbl))
                ]
                combined_parts = [p for p in [text, *table_blocks] if p]
                combined = "\n\n".join(combined_parts).strip()
                if combined:
                    docs.append(
                        Document(
                            page_content=combined,
                            metadata={
                                "source": path.name,
                                "file_path": str(path),
                                "page": page_num,
                                "file_type": "pdf",
                                "has_tables": bool(table_blocks),
                            },
                        )
                    )
        if docs:
            return docs
    except Exception:
        pass

    # Fallback to pypdf if pdfplumber fails on an unusual PDF encoding
    from pypdf import PdfReader

    reader = PdfReader(str(path))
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
                        "has_tables": False,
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
    tenant_id: str = "default",
    parent_chunk_size: int = 1600,
    parent_chunk_overlap: int = 200,
    use_parent_child: bool = False,
) -> list[Document]:
    """Split documents into chunks (or parent-child hierarchies) with tenant-scoped chunk_id."""
    if not documents:
        return []

    id_prefix = f"{tenant_id}::" if tenant_id and tenant_id != "default" else ""

    if not use_parent_child:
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
            chunk.metadata["tenant_id"] = tenant_id
            chunk.metadata["chunk_index"] = idx
            chunk.metadata["chunk_id"] = f"{id_prefix}{source}::p{page}::c{idx}"
        return chunks

    parent_splitter = RecursiveCharacterTextSplitter(
        chunk_size=parent_chunk_size,
        chunk_overlap=parent_chunk_overlap,
        separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
    )
    child_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
    )

    parents = parent_splitter.split_documents(documents)
    all_children: list[Document] = []
    per_source_counter: dict[str, int] = {}

    for p_idx, parent_doc in enumerate(parents):
        source = str(parent_doc.metadata.get("source", "unknown"))
        page = parent_doc.metadata.get("page", 1)
        parent_id = f"{id_prefix}{source}::p{page}::parent{p_idx}"
        children = child_splitter.split_documents([parent_doc])
        for child in children:
            idx = per_source_counter.get(source, 0)
            per_source_counter[source] = idx + 1
            child.metadata["tenant_id"] = tenant_id
            child.metadata["parent_id"] = parent_id
            child.metadata["parent_content"] = parent_doc.page_content
            child.metadata["chunk_index"] = idx
            child.metadata["chunk_id"] = f"{id_prefix}{source}::p{page}::c{idx}"
            all_children.append(child)

    return all_children


def load_and_split_file(
    path: Path | str,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
    tenant_id: str = "default",
    use_parent_child: bool = False,
) -> list[Document]:
    """Load a single file and return split chunks."""
    resolved = Path(path)
    raw_docs = load_file(resolved)
    return split_documents(
        raw_docs,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        tenant_id=tenant_id,
        use_parent_child=use_parent_child,
    )


def load_and_split_directory(
    directory: Path | str,
    chunk_size: int = 800,
    chunk_overlap: int = 150,
    tenant_id: str = "default",
    use_parent_child: bool = False,
    parent_chunk_size: int = 1600,
    parent_chunk_overlap: int = 200,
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
    return split_documents(
        raw_docs,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        tenant_id=tenant_id,
        parent_chunk_size=parent_chunk_size,
        parent_chunk_overlap=parent_chunk_overlap,
        use_parent_child=use_parent_child,
    )
