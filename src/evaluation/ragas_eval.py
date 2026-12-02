"""Three-stage RAGAS evaluation comparing similarity, hybrid, and hybrid_rerank pipelines."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from datasets import Dataset
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from src.config import PROJECT_ROOT, RetrievalMode, Settings
from src.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk

PIPELINE_STAGES: tuple[RetrievalMode, ...] = ("similarity", "hybrid", "hybrid_rerank")


@dataclass(slots=True)
class EvaluationExample:
    """Single golden evaluation item."""

    id: str
    user_input: str
    reference: str
    expected_source: str = ""
    expected_terms: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PipelineEvalResult:
    """Aggregated evaluation metrics for one retrieval pipeline stage."""

    mode: RetrievalMode
    num_samples: int
    context_precision: float | None
    context_recall: float | None
    faithfulness: float | None
    answer_relevancy: float | None
    source_hit_rate: float
    term_recall: float
    mrr: float
    avg_retrieval_ms: float
    per_sample: list[dict[str, Any]] = field(default_factory=list)


def load_eval_dataset(path: Path | str | None = None) -> list[EvaluationExample]:
    """Load golden evaluation dataset JSON."""
    target = Path(path) if path else (PROJECT_ROOT / "data" / "eval" / "eval_dataset.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return [
        EvaluationExample(
            id=str(item.get("id", f"item-{i}")),
            user_input=item["user_input"],
            reference=item["reference"],
            expected_source=item.get("expected_source", ""),
            expected_terms=list(item.get("expected_terms", [])),
        )
        for i, item in enumerate(raw, start=1)
    ]


def _compute_retrieval_diagnostics(
    chunks: list[RetrievedChunk],
    expected_source: str,
    expected_terms: list[str],
) -> tuple[float, float, float]:
    """Compute deterministic source hit rate, term recall, and MRR for retrieved chunks."""
    if not chunks:
        return 0.0, 0.0, 0.0

    source_hit = 0.0
    mrr = 0.0
    if expected_source:
        for rank, chunk in enumerate(chunks, start=1):
            if str(chunk.metadata.get("source", "")) == expected_source:
                source_hit = 1.0
                mrr = 1.0 / rank
                break
    else:
        source_hit = 1.0
        mrr = 1.0

    if expected_terms:
        combined = " ".join(c.content.lower() for c in chunks)
        matched = sum(1 for term in expected_terms if term.lower() in combined)
        term_recall = matched / len(expected_terms)
    else:
        term_recall = 1.0

    return source_hit, term_recall, mrr


def _generate_rag_answer(
    llm: BaseChatModel,
    question: str,
    contexts: list[str],
) -> str:
    """Generate a grounded answer from retrieved contexts using the configured LLM."""
    context_block = "\n\n".join(f"[{i}] {ctx}" for i, ctx in enumerate(contexts, start=1))
    messages = [
        SystemMessage(
            content=(
                "Answer the user question strictly using the provided context excerpts. "
                "Be concise, factual, and preserve exact numbers and identifiers."
            )
        ),
        HumanMessage(
            content=f"Context:\n{context_block}\n\nQuestion: {question}\n\nAnswer:"
        ),
    ]
    response = llm.invoke(messages)
    return str(response.content).strip()


def _run_ragas_metrics(
    records: list[dict[str, Any]],
    eval_llm: BaseChatModel,
    embeddings: Any,
) -> tuple[dict[str, float | None], list[dict[str, float | None]]]:
    """Execute RAGAS evaluation on collected (user_input, response, retrieved_contexts, reference) rows."""
    from ragas import evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import (
        answer_relevancy,
        context_precision,
        context_recall,
        faithfulness,
    )
    from ragas.run_config import RunConfig

    dataset = Dataset.from_dict(
        {
            "user_input": [r["user_input"] for r in records],
            "response": [r["response"] for r in records],
            "retrieved_contexts": [r["retrieved_contexts"] for r in records],
            "reference": [r["reference"] for r in records],
        }
    )

    wrapped_llm = LangchainLLMWrapper(eval_llm)
    wrapped_embeddings = LangchainEmbeddingsWrapper(embeddings)
    # Use strictness=1 for answer_relevancy because Groq supports n=1 completions per call
    answer_relevancy.strictness = 1
    metrics = [context_precision, context_recall, faithfulness, answer_relevancy]
    run_cfg = RunConfig(max_workers=2, max_retries=6, max_wait=60, timeout=120)

    result = evaluate(
        dataset=dataset,
        metrics=metrics,
        llm=wrapped_llm,
        embeddings=wrapped_embeddings,
        run_config=run_cfg,
        raise_exceptions=False,
    )

    df = result.to_pandas()
    metric_names = ["context_precision", "context_recall", "faithfulness", "answer_relevancy"]
    # Handle possible metric column aliases across ragas versions
    col_map: dict[str, str] = {}
    for name in metric_names:
        if name in df.columns:
            col_map[name] = name
        else:
            for col in df.columns:
                if name in col.lower():
                    col_map[name] = col
                    break

    summary: dict[str, float | None] = {}
    for name in metric_names:
        col = col_map.get(name)
        if col and col in df.columns:
            series = df[col].dropna()
            summary[name] = round(float(series.mean()), 4) if len(series) > 0 else None
        else:
            summary[name] = None

    per_row: list[dict[str, float | None]] = []
    for idx in range(len(df)):
        row_scores: dict[str, float | None] = {}
        for name in metric_names:
            col = col_map.get(name)
            if col and col in df.columns:
                val = df.iloc[idx][col]
                row_scores[name] = round(float(val), 4) if val == val else None
            else:
                row_scores[name] = None
        per_row.append(row_scores)

    return summary, per_row


def evaluate_single_stage(
    mode: RetrievalMode,
    retriever: HybridRetriever,
    examples: list[EvaluationExample],
    settings: Settings,
    llm: BaseChatModel | None = None,
    retrieval_only: bool = False,
    k: int | None = None,
) -> PipelineEvalResult:
    """Evaluate one retrieval stage (similarity | hybrid | hybrid_rerank)."""
    top_k = k or settings.retrieval_final_k
    eval_llm = llm
    if not retrieval_only and eval_llm is None:
        if not settings.groq_api_key:
            raise ValueError(
                "GROQ_API_KEY is required for full RAGAS LLM evaluation. "
                "Use retrieval_only=True for offline deterministic retrieval diagnostics."
            )
        eval_llm = ChatGroq(
            model=settings.groq_eval_model,
            temperature=0.0,
            api_key=settings.groq_api_key,
        )

    records: list[dict[str, Any]] = []
    hit_rates: list[float] = []
    term_recalls: list[float] = []
    mrrs: list[float] = []
    retrieval_latencies_ms: list[float] = []

    # Warm up local models so cold-load latency does not skew steady-state retrieval timing
    _ = retriever.embeddings
    if mode == "hybrid_rerank":
        _ = retriever.reranker

    for ex in examples:
        t0 = time.perf_counter()
        chunks = retriever.retrieve(query=ex.user_input, mode=mode, k=top_k)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        retrieval_latencies_ms.append(elapsed_ms)

        contexts = [c.content for c in chunks]
        hit, trec, mrr = _compute_retrieval_diagnostics(
            chunks, ex.expected_source, ex.expected_terms
        )
        hit_rates.append(hit)
        term_recalls.append(trec)
        mrrs.append(mrr)

        response_text = ""
        if not retrieval_only and eval_llm is not None:
            response_text = _generate_rag_answer(eval_llm, ex.user_input, contexts)

        records.append(
            {
                "id": ex.id,
                "user_input": ex.user_input,
                "response": response_text,
                "retrieved_contexts": contexts,
                "reference": ex.reference,
                "sources": [c.metadata.get("source", "unknown") for c in chunks],
                "source_hit": hit,
                "term_recall": round(trec, 4),
                "mrr": round(mrr, 4),
                "retrieval_ms": round(elapsed_ms, 2),
            }
        )

    ragas_summary: dict[str, float | None] = {
        "context_precision": None,
        "context_recall": None,
        "faithfulness": None,
        "answer_relevancy": None,
    }
    if not retrieval_only and eval_llm is not None:
        ragas_summary, per_row_scores = _run_ragas_metrics(
            records=records,
            eval_llm=eval_llm,
            embeddings=retriever.embeddings,
        )
        for rec, scores in zip(records, per_row_scores):
            rec.update(scores)

    n = len(examples) or 1
    return PipelineEvalResult(
        mode=mode,
        num_samples=len(examples),
        context_precision=ragas_summary["context_precision"],
        context_recall=ragas_summary["context_recall"],
        faithfulness=ragas_summary["faithfulness"],
        answer_relevancy=ragas_summary["answer_relevancy"],
        source_hit_rate=round(sum(hit_rates) / n, 4),
        term_recall=round(sum(term_recalls) / n, 4),
        mrr=round(sum(mrrs) / n, 4),
        avg_retrieval_ms=round(sum(retrieval_latencies_ms) / n, 2),
        per_sample=records,
    )


def save_evaluation_reports(
    results: list[PipelineEvalResult],
    output_dir: Path | str | None = None,
) -> tuple[Path, Path]:
    """Save structured JSON and Markdown comparison reports."""
    out_dir = Path(output_dir) if output_dir else (PROJECT_ROOT / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / "ragas_comparison.json"
    md_path = out_dir / "ragas_comparison.md"

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stages": [asdict(r) for r in results],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _fmt(val: float | None) -> str:
        return f"{val:.3f}" if val is not None else "N/A (offline)"

    lines = [
        "# RAGAS 3-Stage Retrieval Pipeline Evaluation",
        "",
        f"Generated at: `{payload['generated_at']}`",
        "",
        "| Stage | Context Precision | Context Recall | Faithfulness | Answer Relevancy | Source Hit@k | Term Recall | MRR | Avg Retrieval (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| `{r.mode}` | {_fmt(r.context_precision)} | {_fmt(r.context_recall)} | "
            f"{_fmt(r.faithfulness)} | {_fmt(r.answer_relevancy)} | "
            f"{r.source_hit_rate:.3f} | {r.term_recall:.3f} | {r.mrr:.3f} | {r.avg_retrieval_ms:.2f} |"
        )
    lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, md_path


def run_three_stage_evaluation(
    settings: Settings,
    retriever: HybridRetriever | None = None,
    dataset_path: Path | str | None = None,
    output_dir: Path | str | None = None,
    retrieval_only: bool = False,
    llm: BaseChatModel | None = None,
) -> tuple[list[PipelineEvalResult], Path, Path]:
    """Run all 3 retrieval evaluations (similarity, hybrid, hybrid_rerank) and save reports."""
    active_retriever = retriever or HybridRetriever(settings=settings)
    if active_retriever.collection_count() == 0:
        active_retriever.ingest_directory(reset=True)

    examples = load_eval_dataset(dataset_path)
    results: list[PipelineEvalResult] = []
    for stage in PIPELINE_STAGES:
        stage_result = evaluate_single_stage(
            mode=stage,
            retriever=active_retriever,
            examples=examples,
            settings=settings,
            llm=llm,
            retrieval_only=retrieval_only,
        )
        results.append(stage_result)

    json_path, md_path = save_evaluation_reports(results, output_dir=output_dir)
    return results, json_path, md_path
