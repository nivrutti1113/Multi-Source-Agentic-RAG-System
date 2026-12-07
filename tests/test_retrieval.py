"""Tests for document ingestion, BM25 sparse search, and 3-stage HybridRetriever."""

from __future__ import annotations

import hashlib
from pathlib import Path

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from src.config import Settings
from src.retrieval.bm25_store import BM25Store
from src.retrieval.hybrid_retriever import HybridRetriever
from src.retrieval.ingest import load_and_split_directory


class DeterministicTestEmbeddings(Embeddings):
    """Lightweight deterministic bag-of-trigrams embedding for fast unit tests."""

    dim: int = 64

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        lowered = text.lower()
        tokens = lowered.split()
        for tok in tokens:
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class KeywordBoostReranker:
    """Mock cross-encoder scoring token overlap between query and chunk."""

    def predict(self, sentences: list[tuple[str, str]]) -> list[float]:
        scores: list[float] = []
        for query, doc in sentences:
            q_terms = set(query.lower().split())
            d_lower = doc.lower()
            overlap = sum(1.0 for term in q_terms if term in d_lower)
            scores.append(overlap)
        return scores


def test_load_and_split_directory(tmp_path: Path):
    sample = tmp_path / "note.md"
    sample.write_text("# Title\n\n" + ("Aurora RAG architecture details. " * 40), encoding="utf-8")

    chunks = load_and_split_directory(tmp_path, chunk_size=200, chunk_overlap=40)
    assert len(chunks) >= 2
    assert chunks[0].metadata["source"] == "note.md"
    assert chunks[0].metadata["chunk_id"].startswith("note.md::p1::c")


def test_bm25_build_save_and_reload(tmp_path: Path):
    idx_path = tmp_path / "bm25.json"
    docs = [
        Document(page_content="AUR-RAG-PRO generated 198.4 million in revenue", metadata={"chunk_id": "1"}),
        Document(page_content="SEV-1 outage SLA requires 15-minute acknowledgment", metadata={"chunk_id": "2"}),
    ]
    store = BM25Store(index_path=idx_path)
    store.build(docs)
    assert idx_path.exists()

    reloaded = BM25Store(index_path=idx_path)
    hits = reloaded.search("AUR-RAG-PRO revenue", k=1)
    assert len(hits) == 1
    assert hits[0][0].metadata["chunk_id"] == "1"


def test_hybrid_retriever_three_stages(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "a.md").write_text(
        "The AUR-RAG-PRO enterprise suite reached $198.4 million FY2025 revenue.",
        encoding="utf-8",
    )
    (docs_dir / "b.md").write_text(
        "SEV-1 incidents have a 15-minute initial acknowledgment SLA.",
        encoding="utf-8",
    )
    (docs_dir / "c.md").write_text(
        "Cross-encoder ms-marco-MiniLM-L-6-v2 reranks candidate chunks after RRF fusion.",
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
    count = retriever.ingest_directory(docs_dir, reset=True)
    assert count == 3
    assert retriever.collection_count() == 3

    for mode in ("similarity", "hybrid", "hybrid_rerank"):
        res = retriever.retrieve("AUR-RAG-PRO revenue", mode=mode, k=2)
        assert len(res) >= 1
        assert res[0].retrieval_stage == mode
        assert any("a.md" == c.metadata.get("source") for c in res)

    # Cached read hits cleanly and invalidates when a source is deleted
    cached_res = retriever.retrieve("AUR-RAG-PRO revenue", mode="hybrid_rerank", k=2)
    assert len(cached_res) == len(res)
    retriever.delete_source("a.md", tenant_id="default")
    after_del = retriever.retrieve("AUR-RAG-PRO revenue", mode="hybrid_rerank", k=2)
    assert not any("a.md" == c.metadata.get("source") for c in after_del)


def test_db_chunk_persistence_and_rehydration(tmp_path: Path):
    import shutil

    db_url = f"sqlite:///{(tmp_path / 'persist.db').as_posix()}"
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "policy.md").write_text(
        "Aurora maintains 99.95% uptime SLA for SEV-1 outages.", encoding="utf-8"
    )

    chroma_1 = tmp_path / "chroma_1"
    s1 = Settings(
        DATABASE_URL=db_url,
        CHROMA_PERSIST_DIR=chroma_1,
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conv.db",
        TELEMETRY_DB_PATH=tmp_path / "tel.db",
    )
    r1 = HybridRetriever(settings=s1, embeddings=DeterministicTestEmbeddings(), reranker=KeywordBoostReranker())
    assert r1.ingest_directory(docs_dir, reset=True, tenant_id="ws_cloud_1") == 1

    # Simulate ephemeral container wipe (new empty Chroma/BM25 dir, same DATABASE_URL)
    chroma_2 = tmp_path / "chroma_2"
    shutil.rmtree(chroma_1, ignore_errors=True)
    s2 = Settings(
        DATABASE_URL=db_url,
        CHROMA_PERSIST_DIR=chroma_2,
        DOCUMENTS_DIR=docs_dir,
        SQLITE_DB_PATH=tmp_path / "conv2.db",
        TELEMETRY_DB_PATH=tmp_path / "tel2.db",
    )
    r2 = HybridRetriever(settings=s2, embeddings=DeterministicTestEmbeddings(), reranker=KeywordBoostReranker())
    assert r2.collection_count(tenant_id="ws_cloud_1") == 1
    hits = r2.retrieve("99.95% uptime SLA", mode="hybrid_rerank", tenant_id="ws_cloud_1", k=1)
    assert len(hits) == 1
    assert hits[0].metadata["source"] == "policy.md"
