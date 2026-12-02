"""Interactive Rich CLI for chatting with the Multi-Source Agentic RAG System."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from src.agent.graph import MultiSourceAgenticRAG
from src.config import RetrievalMode, get_settings


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Interactive CLI for Multi-Source Agentic RAG (LangGraph + Groq GPT-OSS 120B)."
    )
    parser.add_argument("--thread-id", default="cli-default", help="Persistent SQLite thread ID.")
    parser.add_argument(
        "--mode",
        choices=["similarity", "hybrid", "hybrid_rerank"],
        default=None,
        help="Retrieval mode override.",
    )
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="Ingest documents from data/documents before starting chat.",
    )
    args = parser.parse_args()

    console = Console()
    settings = get_settings()
    agent = MultiSourceAgenticRAG(settings=settings)

    if args.ingest or agent.retriever.collection_count() == 0:
        count = agent.retriever.ingest_directory(reset=args.ingest)
        console.print(f"[green]Knowledge base ready ({count} chunks indexed).[/green]")

    thread_id: str = args.thread_id
    mode: RetrievalMode = args.mode or settings.retrieval_mode

    console.print(
        Panel(
            f"[bold]Multi-Source Agentic RAG CLI[/bold]\n"
            f"Model: [cyan]{settings.groq_model}[/cyan] | Mode: [magenta]{mode}[/magenta] | "
            f"Thread: [yellow]{thread_id}[/yellow]\n"
            "Commands: /mode <similarity|hybrid|hybrid_rerank>, /threads, /history, /quit",
            border_style="blue",
        )
    )

    while True:
        try:
            user_input = console.input("\n[bold green]You > [/bold green]").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Goodbye.[/dim]")
            break

        if not user_input:
            continue

        if user_input in {"/quit", "/exit"}:
            break
        if user_input.startswith("/mode "):
            candidate = user_input.split(maxsplit=1)[1].strip()
            if candidate in {"similarity", "hybrid", "hybrid_rerank"}:
                mode = candidate  # type: ignore[assignment]
                console.print(f"[magenta]Switched retrieval mode to {mode}[/magenta]")
            else:
                console.print("[red]Valid modes: similarity, hybrid, hybrid_rerank[/red]")
            continue
        if user_input == "/threads":
            threads = agent.session_store.list_threads()
            for t in threads:
                console.print(f"- [yellow]{t.thread_id}[/yellow] | {t.title} ({t.message_count} msgs)")
            continue
        if user_input == "/history":
            for msg in agent.get_history(thread_id):
                console.print(f"[bold]{msg['role']}:[/bold] {msg['content']}")
            continue

        with console.status("[cyan]Reasoning & selecting tools...[/cyan]"):
            response = agent.chat(query=user_input, thread_id=thread_id, retrieval_mode=mode)

        console.print(
            Panel(
                Markdown(response.answer),
                title=(
                    f"Assistant | tools={response.tools_used or ['direct']} | "
                    f"{response.latency_seconds:.2f}s"
                ),
                border_style="cyan",
            )
        )


if __name__ == "__main__":
    main()
