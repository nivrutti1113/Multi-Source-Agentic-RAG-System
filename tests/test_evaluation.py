"""Tests for 3-stage evaluation runner and report generation."""

from __future__ import annotations

from pathlib import Path

from src.config import Settings
from src.evaluation.ragas_eval import load_eval_dataset, run_three_stage_evaluation
from src.retrieval.hybrid_retriever import HybridRetriever
from tests.test_retrieval import DeterministicTestEmbeddings, KeywordBoostReranker


def test_three_stage_offline_evaluation(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "rag_architecture_spec.md").write_text(
        "The pipeline uses BAAI/bge-small-en-v1.5 and cross-encoder/ms-marco-MiniLM-L-6-v2 with RRF k=60.",
        encoding="utf-8",
    )
    (docs_dir / "aurora_q4_financial_report.md").write_text(
        "Aurora Cloud Corp FY2025 total revenue was $412.8 million and Q4 FY2025 revenue was $118.4 million.",
        encoding="utf-8",
    )

    eval_file = tmp_path / "eval.json"
    eval_file.write_text(
        """[
          {
            "id": "q1",
            "category": "exact_numeric",
            "answerable": true,
            "user_input": "What cross-encoder reranker is used?",
            "reference": "cross-encoder/ms-marco-MiniLM-L-6-v2",
            "expected_source": "rag_architecture_spec.md",
            "expected_terms": ["ms-marco-MiniLM-L-6-v2", "k=60"]
          },
          {
            "id": "q2",
            "category": "exact_numeric",
            "answerable": true,
            "user_input": "What was Aurora Cloud Corp FY2025 total revenue?",
            "reference": "$412.8 million",
            "expected_source": "aurora_q4_financial_report.md",
            "expected_terms": ["412.8 million"]
          },
          {
            "id": "adv1",
            "category": "adversarial_unanswerable",
            "answerable": false,
            "user_input": "Which Kubernetes helm chart version is deployed?",
            "reference": "Not present in documents.",
            "expected_source": "",
            "expected_terms": []
          }
        ]""",
        encoding="utf-8",
    )

    settings = Settings(
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conv.db",
        TELEMETRY_DB_PATH=tmp_path / "tel.db",
        CRAG_RERANK_THRESHOLD=1.5,
    )
    retriever = HybridRetriever(
        settings=settings,
        embeddings=DeterministicTestEmbeddings(),
        reranker=KeywordBoostReranker(),
    )
    retriever.ingest_directory(docs_dir, reset=True)

    examples = load_eval_dataset(eval_file)
    assert len(examples) == 3

    results, json_path, md_path = run_three_stage_evaluation(
        settings=settings,
        retriever=retriever,
        dataset_path=eval_file,
        output_dir=tmp_path / "reports",
        retrieval_only=True,
    )

    assert [r.mode for r in results] == ["similarity", "hybrid", "hybrid_rerank"]
    assert json_path.exists()
    assert md_path.exists()
    assert results[-1].source_hit_rate == 1.0
    assert results[-1].term_recall == 1.0
    assert results[-1].num_unanswerable == 1
    assert results[-1].abstention_accuracy == 1.0


def test_public_benchmark_ir_metrics_and_failure_analysis():
    from src.evaluation.public_benchmark import (
        PublicBenchmarkSample,
        analyze_failure_cases,
        compute_ir_metrics,
    )

    m = compute_ir_metrics(["d2", "d1", "d3", "d4"], {"d1": 1})
    assert m["hit@4"] == 1.0
    assert m["mrr@10"] == 0.5
    assert 0.6 < m["ndcg@10"] < 0.7

    samples = [
        PublicBenchmarkSample(query_id="q1", query="exact id query", relevant_docs={"gold": 1}),
    ]
    per_stage = {
        "similarity": {"q1": {"hit@4": 0.0, "hit@10": 0.0, "mrr@10": 0.0, "first_relevant_rank": 0, "top_doc_ids": ["x"]}},
        "hybrid": {"q1": {"hit@4": 1.0, "hit@10": 1.0, "mrr@10": 0.5, "first_relevant_rank": 2, "top_doc_ids": ["x", "gold"]}},
        "hybrid_rerank": {"q1": {"hit@4": 1.0, "hit@10": 1.0, "mrr@10": 1.0, "first_relevant_rank": 1, "top_doc_ids": ["gold", "x"]}},
    }
    fa = analyze_failure_cases(samples, per_stage)
    assert fa["counts"]["similarity_missed_top4"] == 1
    assert fa["counts"]["hybrid_recovered_top4"] == 1
    assert fa["counts"]["hybrid_rerank_recovered_top4"] == 1
    assert fa["similarity_fail_rerank_wins"][0]["query_id"] == "q1"
