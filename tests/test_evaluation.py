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
            "user_input": "What cross-encoder reranker is used?",
            "reference": "cross-encoder/ms-marco-MiniLM-L-6-v2",
            "expected_source": "rag_architecture_spec.md",
            "expected_terms": ["ms-marco-MiniLM-L-6-v2", "k=60"]
          },
          {
            "id": "q2",
            "user_input": "What was Aurora Cloud Corp FY2025 total revenue?",
            "reference": "$412.8 million",
            "expected_source": "aurora_q4_financial_report.md",
            "expected_terms": ["412.8 million"]
          }
        ]""",
        encoding="utf-8",
    )

    settings = Settings(
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conv.db",
        TELEMETRY_DB_PATH=tmp_path / "tel.db",
    )
    retriever = HybridRetriever(
        settings=settings,
        embeddings=DeterministicTestEmbeddings(),
        reranker=KeywordBoostReranker(),
    )
    retriever.ingest_directory(docs_dir, reset=True)

    examples = load_eval_dataset(eval_file)
    assert len(examples) == 2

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
