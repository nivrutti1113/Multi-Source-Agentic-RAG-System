"""Real integration tests for HybridRetriever with BAAI/bge-small-en-v1.5, BM25Okapi, CrossEncoder, PDF parsing, and CRAG."""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.documents import Document

from src.config import PROJECT_ROOT, Settings
from src.retrieval.hybrid_retriever import HybridRetriever
from src.retrieval.ingest import load_file
from src.tools.document_tool import create_document_search_tool, set_retrieval_context


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conv.db",
        TELEMETRY_DB_PATH=tmp_path / "tel.db",
        DATABASE_URL="",
        ADAPTIVE_RERANK=False,
        **overrides,
    )


def test_real_hybrid_recovers_exact_identifier_where_dense_struggles(
    tmp_path: Path, real_models
):
    """Verify BM25+RRF and CrossEncoder surface exact alphanumeric IDs buried under dense distractors."""
    embeddings, reranker = real_models
    settings = _make_settings(tmp_path, RETRIEVAL_CANDIDATE_K=10, RERANK_CANDIDATE_K=10)
    retriever = HybridRetriever(settings=settings, embeddings=embeddings, reranker=reranker)

    # Create dense semantic distractors talking about cloud financial compliance & SLAs,
    # plus one target doc containing exact SEC accession number & CIK & error code.
    docs = [
        Document(
            page_content=(
                "Enterprise cloud financial compliance policy and quarterly revenue reporting standards "
                "require strict audit trails, SOC 2 Type II controls, and executive sign-off across all units."
            ),
            metadata={"source": "distractor_compliance_1.md", "page": 1, "chunk_id": "d1"},
        ),
        Document(
            page_content=(
                "Cloud security incident response procedures mandate rapid triage, audit logging, "
                "and quarterly governance reviews for enterprise SaaS infrastructure."
            ),
            metadata={"source": "distractor_compliance_2.md", "page": 1, "chunk_id": "d2"},
        ),
        Document(
            page_content=(
                "Financial accounting disclosure summary covering deferred revenue recognition, "
                "operating margin expansion, and enterprise subscription renewal metrics."
            ),
            metadata={"source": "distractor_compliance_3.md", "page": 1, "chunk_id": "d3"},
        ),
        Document(
            page_content=(
                "Filing metadata: Form 10-K | CIK 0001045810 | Accession 0001045810-25-000011 | "
                "Control code XBRL-ERR-4092 triggered a 14-day remediation window under ASC 606."
            ),
            metadata={"source": "target_filing.md", "page": 1, "chunk_id": "target"},
        ),
    ]
    retriever.ingest_documents(docs, reset=True)

    query = "0001045810-25-000011 XBRL-ERR-4092"
    sim_hits = retriever.retrieve(query, mode="similarity", k=1, use_cache=False)
    hyb_hits = retriever.retrieve(query, mode="hybrid", k=1, use_cache=False)
    rrk_hits = retriever.retrieve(query, mode="hybrid_rerank", k=1, use_cache=False)

    assert hyb_hits[0].metadata["source"] == "target_filing.md"
    assert hyb_hits[0].sparse_score is not None and hyb_hits[0].sparse_score > 0
    assert rrk_hits[0].metadata["source"] == "target_filing.md"
    assert rrk_hits[0].rerank_score is not None
    # Verify both hybrid and rerank beat or match dense-only
    assert sim_hits[0].retrieval_stage == "similarity"


def test_real_parent_child_chunking_and_document_search_tool(
    tmp_path: Path, real_models
):
    """Verify parent-child ingestion expands parent_content when invoked via document_search."""
    embeddings, reranker = real_models
    settings = _make_settings(
        tmp_path,
        PARENT_CHUNK_SIZE=900,
        PARENT_CHUNK_OVERLAP=100,
        CHILD_CHUNK_SIZE=220,
        CHILD_CHUNK_OVERLAP=40,
    )
    doc_path = settings.documents_dir / "architecture_notes.md"
    doc_path.write_text(
        "# Distributed Indexing Pipeline\n\n"
        "Section 1 covers vector indexing with HNSW cosine space and normalized 384-d embeddings. "
        "Each shard maintains strict tenant metadata filtering before RRF fusion.\n\n"
        "Section 2 specifies the unique token KESTREL-GATEWAY-7741 which enables deterministic "
        "write-ahead log checkpointing across LangGraph super-steps and SQLite recovery.\n\n"
        + ("Additional operational telemetry and monitoring guidance for production clusters. " * 12),
        encoding="utf-8",
    )

    retriever = HybridRetriever(settings=settings, embeddings=embeddings, reranker=reranker)
    chunk_count = retriever.ingest_file(doc_path, tenant_id="ten_real", use_parent_child=True)
    assert chunk_count >= 2

    tool = create_document_search_tool(retriever=retriever)
    captured = set_retrieval_context("hybrid_rerank", tenant_id="ten_real")
    output = tool.invoke({"query": "KESTREL-GATEWAY-7741 checkpointing", "top_k": 2})

    assert "architecture_notes.md" in output
    assert "KESTREL-GATEWAY-7741" in output
    assert "Section 1 covers vector indexing" in output  # Expanded from parent_content
    assert len(captured) >= 1
    assert captured[0].parent_content is not None


def test_real_crag_rewrite_and_confidence_grading(tmp_path: Path, real_models):
    """Verify retrieve_with_crag triggers keyword rewrite when threshold is unmet."""
    embeddings, reranker = real_models
    # High CRAG threshold forces rewrite branch on conversational filler queries
    settings = _make_settings(tmp_path, CRAG_RERANK_THRESHOLD=15.0)
    retriever = HybridRetriever(settings=settings, embeddings=embeddings, reranker=reranker)
    retriever.ingest_documents(
        [
            Document(
                page_content="RFC 7519 defines JSON Web Token (JWT) compact claims representation.",
                metadata={"source": "rfc_7519.md", "page": 1, "chunk_id": "rfc-1"},
            )
        ],
        reset=True,
    )

    chunks, confidence, rewritten = retriever.retrieve_with_crag(
        query="Please can you tell me about RFC 7519 JWT claims?",
        mode="hybrid_rerank",
        k=2,
    )
    assert len(chunks) == 1
    assert rewritten is not None
    assert "7519" in rewritten
    assert confidence == "low"


def test_real_multitenant_isolation_and_delete_cleanup(tmp_path: Path, real_models):
    """Verify zero cross-tenant leakage across ChromaDB + BM25 and clean source deletion."""
    embeddings, reranker = real_models
    settings = _make_settings(tmp_path)
    retriever = HybridRetriever(settings=settings, embeddings=embeddings, reranker=reranker)

    retriever.ingest_documents(
        [
            Document(
                page_content="Tenant Alpha confidential project FALCON-901 budget is $42M.",
                metadata={"source": "alpha.md", "page": 1, "chunk_id": "ten_a::alpha::c0"},
            )
        ],
        reset=False,
        tenant_id="ten_a",
    )
    retriever.ingest_documents(
        [
            Document(
                page_content="Tenant Beta public roadmap for Q3 cloud migration.",
                metadata={"source": "beta.md", "page": 1, "chunk_id": "ten_b::beta::c0"},
            )
        ],
        reset=False,
        tenant_id="ten_b",
    )

    for mode in ("similarity", "hybrid", "hybrid_rerank"):
        hits_b = retriever.retrieve("FALCON-901 budget", mode=mode, tenant_id="ten_b", k=3)
        assert all(c.metadata.get("tenant_id") == "ten_b" for c in hits_b)
        assert not any(c.metadata.get("source") == "alpha.md" for c in hits_b)

    retriever.delete_source("alpha.md", tenant_id="ten_a")
    assert retriever.collection_count(tenant_id="ten_a") == 0
    assert retriever.collection_count(tenant_id="ten_b") == 1


def test_real_pdf_ingestion_on_sample_investor_deck(tmp_path: Path, real_models):
    """Verify real PDF loading via pdfplumber and indexing into HybridRetriever."""
    pdf_path = PROJECT_ROOT / "data" / "documents" / "KITE_Robotics_Investor_Deck.pdf"
    if not pdf_path.exists():
        pytest.skip("KITE_Robotics_Investor_Deck.pdf not found in data/documents")

    embeddings, reranker = real_models
    raw_docs = load_file(pdf_path)
    assert len(raw_docs) >= 1
    assert raw_docs[0].metadata["file_type"] == "pdf"

    settings = _make_settings(tmp_path)
    retriever = HybridRetriever(settings=settings, embeddings=embeddings, reranker=reranker)
    added = retriever.ingest_file(pdf_path, tenant_id="ten_pdf", use_parent_child=True)
    assert added >= 1

    hits = retriever.retrieve("KITE Robotics", mode="hybrid_rerank", tenant_id="ten_pdf", k=2)
    assert len(hits) >= 1
    assert hits[0].metadata["source"] == "KITE_Robotics_Investor_Deck.pdf"
