"""Hybrid retriever combining ChromaDB dense search, BM25 sparse search, RRF fusion, and Cross-Encoder reranking."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from src.config import RetrievalMode, Settings
from src.retrieval.bm25_store import BM25Store
from src.retrieval.ingest import load_and_split_directory

if TYPE_CHECKING:
    from langchain_chroma import Chroma


class RerankerProtocol(Protocol):
    """Protocol for cross-encoder rerankers (enables easy mocking in tests)."""

    def predict(self, sentences: list[tuple[str, str]]) -> Any: ...


@dataclass(slots=True)
class RetrievedChunk:
    """Structured retrieval result with stage-level scores for transparency and eval."""

    chunk_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    dense_score: float | None = None
    sparse_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    final_score: float = 0.0
    retrieval_stage: str = "hybrid_rerank"


class HybridRetriever:
    """Supports similarity, hybrid (Chroma + BM25 RRF), and hybrid_rerank (+ Cross-Encoder)."""

    def __init__(
        self,
        settings: Settings,
        embeddings: Embeddings | None = None,
        reranker: RerankerProtocol | None = None,
    ) -> None:
        self.settings = settings
        self.persist_dir: Path = settings.resolve_path(settings.chroma_persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.bm25_path = self.persist_dir / "bm25_index.json"

        self._embeddings = embeddings
        self._reranker = reranker
        self._vector_store: Chroma | None = None
        self.bm25_store = BM25Store(index_path=self.bm25_path)

    @property
    def embeddings(self) -> Embeddings:
        if self._embeddings is None:
            from langchain_huggingface import HuggingFaceEmbeddings

            try:
                self._embeddings = HuggingFaceEmbeddings(
                    model_name=self.settings.embedding_model,
                    model_kwargs={"local_files_only": True},
                    encode_kwargs={"normalize_embeddings": True},
                )
            except Exception:
                self._embeddings = HuggingFaceEmbeddings(
                    model_name=self.settings.embedding_model,
                    encode_kwargs={"normalize_embeddings": True},
                )
        return self._embeddings

    @property
    def reranker(self) -> RerankerProtocol:
        if self._reranker is None:
            from sentence_transformers import CrossEncoder

            try:
                self._reranker = CrossEncoder(
                    self.settings.cross_encoder_model,
                    local_files_only=True,
                )
            except Exception:
                self._reranker = CrossEncoder(self.settings.cross_encoder_model)
        return self._reranker

    @property
    def vector_store(self) -> "Chroma":
        if self._vector_store is None:
            from langchain_chroma import Chroma

            self._vector_store = Chroma(
                collection_name=self.settings.chroma_collection_name,
                embedding_function=self.embeddings,
                persist_directory=str(self.persist_dir),
                collection_metadata={"hnsw:space": "cosine"},
            )
        return self._vector_store

    def collection_count(self) -> int:
        """Return indexed chunk count without eagerly loading PyTorch embeddings."""
        if self._vector_store is not None:
            try:
                return int(self._vector_store._collection.count())
            except Exception:
                pass
        if self.bm25_store.size > 0:
            return self.bm25_store.size
        try:
            import chromadb

            client = chromadb.PersistentClient(path=str(self.persist_dir))
            coll = client.get_or_create_collection(self.settings.chroma_collection_name)
            return int(coll.count())
        except Exception:
            return self.bm25_store.size

    def ingest_documents(self, documents: list[Document], reset: bool = False) -> int:
        """Index chunked documents into both ChromaDB and BM25Store."""
        if reset:
            try:
                self.vector_store.delete_collection()
            except Exception:
                pass
            self._vector_store = None

        if not documents:
            if reset:
                self.bm25_store.build([])
            return 0

        ids = [
            str(doc.metadata.get("chunk_id") or f"doc-{i}")
            for i, doc in enumerate(documents)
        ]
        # Upsert into ChromaDB so repeated ingestion does not duplicate chunk IDs
        self.vector_store.add_documents(documents=documents, ids=ids)

        if reset or self.bm25_store.size == 0:
            self.bm25_store.build(documents)
        else:
            existing_by_id = {
                str(d.metadata.get("chunk_id") or f"existing-{idx}"): d
                for idx, d in enumerate(self.bm25_store.documents)
            }
            for cid, doc in zip(ids, documents):
                existing_by_id[cid] = doc
            self.bm25_store.build(list(existing_by_id.values()))
        return len(documents)

    def ingest_directory(
        self, directory: Path | str | None = None, reset: bool = True
    ) -> int:
        """Load, split, and index all documents from the configured documents folder."""
        target = Path(directory) if directory else self.settings.resolve_path(self.settings.documents_dir)
        chunks = load_and_split_directory(
            target,
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )
        return self.ingest_documents(chunks, reset=reset)

    def _dense_search(self, query: str, k: int) -> list[tuple[Document, float]]:
        count = self.collection_count()
        if count == 0:
            return []
        results = self.vector_store.similarity_search_with_score(query, k=min(k, count))
        # Convert cosine distance [0, 2] to bounded similarity [0, 1] without warnings
        return [(doc, max(0.0, 1.0 - float(dist) / 2.0)) for doc, dist in results]

    def _sparse_search(self, query: str, k: int) -> list[tuple[Document, float]]:
        return self.bm25_store.search(query, k=k)

    def _hybrid_rrf(self, query: str, candidate_k: int) -> list[RetrievedChunk]:
        dense_hits = self._dense_search(query, k=candidate_k)
        sparse_hits = self._sparse_search(query, k=candidate_k)

        rrf_k = self.settings.rrf_k
        w_dense = self.settings.dense_weight
        w_sparse = self.settings.sparse_weight

        merged: dict[str, RetrievedChunk] = {}

        def _get_id(doc: Document) -> str:
            return str(doc.metadata.get("chunk_id") or hash(doc.page_content))

        for rank, (doc, score) in enumerate(dense_hits, start=1):
            cid = _get_id(doc)
            entry = merged.setdefault(
                cid,
                RetrievedChunk(
                    chunk_id=cid,
                    content=doc.page_content,
                    metadata=dict(doc.metadata),
                    retrieval_stage="hybrid",
                ),
            )
            entry.dense_score = score
            entry.rrf_score = (entry.rrf_score or 0.0) + w_dense * (1.0 / (rrf_k + rank))

        for rank, (doc, score) in enumerate(sparse_hits, start=1):
            cid = _get_id(doc)
            entry = merged.setdefault(
                cid,
                RetrievedChunk(
                    chunk_id=cid,
                    content=doc.page_content,
                    metadata=dict(doc.metadata),
                    retrieval_stage="hybrid",
                ),
            )
            entry.sparse_score = score
            entry.rrf_score = (entry.rrf_score or 0.0) + w_sparse * (1.0 / (rrf_k + rank))

        ranked = sorted(
            merged.values(),
            key=lambda c: c.rrf_score or 0.0,
            reverse=True,
        )
        for chunk in ranked:
            chunk.final_score = chunk.rrf_score or 0.0
        return ranked[:candidate_k]

    def retrieve(
        self,
        query: str,
        mode: RetrievalMode | None = None,
        k: int | None = None,
        candidate_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Retrieve relevant document chunks using similarity, hybrid, or hybrid_rerank."""
        active_mode: RetrievalMode = mode or self.settings.retrieval_mode
        final_k = k or self.settings.retrieval_final_k
        cand_k = candidate_k or max(self.settings.retrieval_candidate_k, final_k * 2)

        if active_mode == "similarity":
            hits = self._dense_search(query, k=final_k)
            return [
                RetrievedChunk(
                    chunk_id=str(doc.metadata.get("chunk_id") or hash(doc.page_content)),
                    content=doc.page_content,
                    metadata=dict(doc.metadata),
                    dense_score=score,
                    final_score=score,
                    retrieval_stage="similarity",
                )
                for doc, score in hits
            ]

        hybrid_candidates = self._hybrid_rrf(query, candidate_k=cand_k)
        if active_mode == "hybrid" or not hybrid_candidates:
            return hybrid_candidates[:final_k]

        # active_mode == "hybrid_rerank"
        pairs = [(query, chunk.content) for chunk in hybrid_candidates]
        scores = self.reranker.predict(pairs)
        for chunk, r_score in zip(hybrid_candidates, scores):
            score_val = float(r_score)
            chunk.rerank_score = score_val
            chunk.final_score = score_val
            chunk.retrieval_stage = "hybrid_rerank"

        reranked = sorted(
            hybrid_candidates,
            key=lambda c: c.rerank_score if c.rerank_score is not None else -1e9,
            reverse=True,
        )
        return reranked[:final_k]
