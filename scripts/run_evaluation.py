"""CLI script to run the 3-stage RAGAS evaluation (similarity, hybrid, hybrid_rerank)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from rich.console import Console
from rich.table import Table

from src.config import get_settings
from src.evaluation.ragas_eval import run_three_stage_evaluation


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate RAG pipeline 3 times: similarity, hybrid, and hybrid_rerank."
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default=None,
        help="Path to evaluation JSON dataset (defaults to data/eval/eval_dataset.json).",
    )
    parser.add_argument(
        "--retrieval-only",
        action="store_true",
        help="Run deterministic retrieval diagnostics only (no Groq/RAGAS LLM calls).",
    )
    args = parser.parse_args()

    console = Console()
    settings = get_settings()

    console.print("[bold cyan]Running 3-Stage RAG Evaluation...[/bold cyan]")
    results, json_path, md_path = run_three_stage_evaluation(
        settings=settings,
        dataset_path=args.dataset,
        retrieval_only=args.retrieval_only,
    )

    table = Table(title="3-Stage RAG Evaluation Comparison")
    table.add_column("Stage", style="cyan", no_wrap=True)
    table.add_column("Context Precision", justify="right")
    table.add_column("Context Recall", justify="right")
    table.add_column("Faithfulness", justify="right")
    table.add_column("Answer Relevancy", justify="right")
    table.add_column("Source Hit@k", justify="right")
    table.add_column("Term Recall", justify="right")
    table.add_column("MRR", justify="right")
    table.add_column("Avg Retrieval (ms)", justify="right")

    def _fmt(v: float | None) -> str:
        return f"{v:.3f}" if v is not None else "N/A"

    for r in results:
        table.add_row(
            r.mode,
            _fmt(r.context_precision),
            _fmt(r.context_recall),
            _fmt(r.faithfulness),
            _fmt(r.answer_relevancy),
            f"{r.source_hit_rate:.3f}",
            f"{r.term_recall:.3f}",
            f"{r.mrr:.3f}",
            f"{r.avg_retrieval_ms:.2f}",
        )

    console.print(table)
    console.print(f"[green]Saved JSON report:[/green] {json_path}")
    console.print(f"[green]Saved Markdown report:[/green] {md_path}")


if __name__ == "__main__":
    main()
