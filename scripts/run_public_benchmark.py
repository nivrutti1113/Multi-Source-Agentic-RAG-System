"""CLI runner for public IR benchmarks (BEIR SciFact, FiQA, NFCorpus) across all 3 retrieval stages."""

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
from src.evaluation.public_benchmark import evaluate_public_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate similarity, hybrid, and hybrid_rerank on a public BEIR benchmark."
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default="scifact",
        choices=["scifact", "fiqa", "nfcorpus"],
        help="BEIR dataset name (default: scifact).",
    )
    parser.add_argument(
        "--max-queries",
        type=int,
        default=None,
        help="Optional max number of test queries (defaults to full test set).",
    )
    parser.add_argument(
        "--max-corpus",
        type=int,
        default=None,
        help="Optional max corpus size (always retains gold docs + random distractors).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=10,
        help="Evaluation cutoff k (default: 10).",
    )
    parser.add_argument(
        "--rerank-candidate-k",
        type=int,
        default=20,
        help="Number of RRF candidates scored by cross-encoder (default: 20).",
    )
    parser.add_argument(
        "--rerank-max-chars",
        type=int,
        default=1500,
        help="Maximum characters per passage passed to the cross-encoder (default: 1500).",
    )
    parser.add_argument(
        "--adaptive-rerank",
        action="store_true",
        help="Enable adaptive rerank gating during benchmark (default: off for pure comparison).",
    )
    parser.add_argument(
        "--force-reindex",
        action="store_true",
        help="Force rebuild of the benchmark Chroma/BM25 index.",
    )
    args = parser.parse_args()

    console = Console()
    settings = get_settings()

    console.print(
        f"[bold cyan]Running Public Benchmark ({args.dataset})...[/bold cyan]"
    )
    results, failure_analysis, json_path, md_path = evaluate_public_benchmark(
        dataset_name=args.dataset,
        settings=settings,
        max_queries=args.max_queries,
        max_corpus=args.max_corpus,
        top_k=args.top_k,
        rerank_candidate_k=args.rerank_candidate_k,
        rerank_max_chars=args.rerank_max_chars,
        adaptive_rerank=args.adaptive_rerank,
        force_reindex=args.force_reindex,
    )

    table = Table(title=f"BEIR {args.dataset} — 3-Stage Retrieval Comparison")
    table.add_column("Stage", style="cyan", no_wrap=True)
    table.add_column("Corpus", justify="right")
    table.add_column("Queries", justify="right")
    table.add_column("NDCG@10", justify="right")
    table.add_column("MRR@10", justify="right")
    table.add_column("Recall@10", justify="right")
    table.add_column("Hit@4", justify="right")
    table.add_column("Avg (ms)", justify="right")
    table.add_column("P95 (ms)", justify="right")

    for r in results:
        table.add_row(
            r.mode,
            str(r.corpus_size),
            str(r.num_queries),
            f"{r.ndcg_at_10:.4f}",
            f"{r.mrr_at_10:.4f}",
            f"{r.recall_at_10:.4f}",
            f"{r.hit_at_4:.4f}",
            f"{r.avg_ms:.1f}",
            f"{r.p95_ms:.1f}",
        )

    console.print(table)
    counts = failure_analysis.get("counts", {})
    console.print(
        f"[bold]Similarity top-4 misses:[/bold] {counts.get('similarity_missed_top4', 0)} | "
        f"[bold green]Recovered by Hybrid:[/bold green] {counts.get('hybrid_recovered_top4', 0)} | "
        f"[bold green]Recovered by Hybrid+Rerank:[/bold green] {counts.get('hybrid_rerank_recovered_top4', 0)}"
    )
    console.print(f"[green]Saved JSON:[/green] {json_path}")
    console.print(f"[green]Saved Markdown:[/green] {md_path}")


if __name__ == "__main__":
    main()
