"""CLI script to load, chunk, and index documents into ChromaDB and BM25."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rich.console import Console

from src.config import get_settings
from src.retrieval.hybrid_retriever import HybridRetriever


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest documents into ChromaDB dense store and BM25 sparse index."
    )
    parser.add_argument(
        "--dir",
        type=str,
        default=None,
        help="Optional directory path containing PDF/MD/TXT/CSV files (defaults to settings.documents_dir).",
    )
    parser.add_argument(
        "--no-reset",
        action="store_true",
        help="Append/upsert into existing index instead of resetting first.",
    )
    args = parser.parse_args()

    console = Console()
    settings = get_settings()
    retriever = HybridRetriever(settings=settings)

    target_dir = args.dir or str(settings.resolve_path(settings.documents_dir))
    console.print(f"[bold cyan]Ingesting documents from:[/bold cyan] {target_dir}")
    count = retriever.ingest_directory(directory=target_dir, reset=not args.no_reset)
    console.print(
        f"[bold green]Done![/bold green] Indexed [bold]{count}[/bold] chunks into ChromaDB & BM25."
    )


if __name__ == "__main__":
    main()
