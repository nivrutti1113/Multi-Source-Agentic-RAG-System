"""Hybrid retriever with ChromaDB dense search, BM25 sparse search, RRF fusion, Cross-Encoder reranking, parent-child expansion, tenant isolation, and CRAG."""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from src.config import RetrievalMode, Settings
from src.retrieval.bm25_store import BM25Store
from src.retrieval.ingest import load_and_split_directory, load_and_split_file

if TYPE_CHECKING:
    from langchain_chroma import Chroma

_FILLER_WORDS = {
    "what", "who", "where", "when", "why", "how", "is", "are", "was", "were",
    "the", "a", "an", "of", "in", "on", "for", "to", "from", "tell", "me",
    "about", "give", "please", "can", "you", "find", "show", "much", "many",
    "does", "do", "did", "and", "or", "with", "amount", "value",
}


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
    parent_content: str | None = None


def _rewrite_query_for_crag(query: str) -> str:
    """Extract high-signal terms/acronyms from a natural-language question for CRAG fallback."""
    tokens = re.findall(r"[A-Za-z0-9._-]+", query)
    kept = [t for t in tokens if t.lower() not in _FILLER_WORDS and len(t) > 1]
    return " ".join(kept) if kept else query


class HybridRetriever:
    """Supports similarity, hybrid (Chroma + BM25 RRF), and hybrid_rerank (+ Cross-Encoder) with tenant isolation & CRAG."""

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
        self._chroma_client: Any = None
        self._vector_store: Chroma | None = None
        self._lock = threading.RLock()
        self.bm25_store = BM25Store(index_path=self.bm25_path)

    @property
    def chroma_client(self) -> Any:
        with self._lock:
            if self._chroma_client is None:
                import chromadb

                self._chroma_client = chromadb.PersistentClient(
                    path=str(self.persist_dir)
                )
            return self._chroma_client

    @property
    def embeddings(self) -> Embeddings:
        with self._lock:
            if self._embeddings is None:
                from langchain_huggingface import HuggingFaceEmbeddings

                # ZeroGPU main process cannot allocate CUDA outside @spaces.GPU; force CPU when SPACES_ZERO_GPU=1.
                device = os.environ.get("EMBEDDING_DEVICE") or (
                    "cpu" if os.environ.get("SPACES_ZERO_GPU") == "1" else None
                )
                extra_kwargs = {"device": device} if device else {}
                try:
                    self._embeddings = HuggingFaceEmbeddings(
                        model_name=self.settings.embedding_model,
                        model_kwargs={"local_files_only": True, **extra_kwargs},
                        encode_kwargs={"normalize_embeddings": True},
                    )
                except Exception:
                    self._embeddings = HuggingFaceEmbeddings(
                        model_name=self.settings.embedding_model,
                        model_kwargs=extra_kwargs,
                        encode_kwargs={"normalize_embeddings": True},
                    )
            return self._embeddings

    @property
    def reranker(self) -> RerankerProtocol:
        with self._lock:
            if self._reranker is None:
                from sentence_transformers import CrossEncoder

                device = os.environ.get("EMBEDDING_DEVICE") or (
                    "cpu" if os.environ.get("SPACES_ZERO_GPU") == "1" else None
                )
                device_kwargs = {"device": device} if device else {}
                try:
                    self._reranker = CrossEncoder(
                        self.settings.cross_encoder_model,
                        local_files_only=True,
                        **device_kwargs,
                    )
                except Exception:
                    self._reranker = CrossEncoder(
                        self.settings.cross_encoder_model,
                        **device_kwargs,
                    )
            return self._reranker

    @property
    def vector_store(self) -> "Chroma":
        with self._lock:
            if self._vector_store is None:
                from langchain_chroma import Chroma

                self._vector_store = Chroma(
                    client=self.chroma_client,
                    collection_name=self.settings.chroma_collection_name,
                    embedding_function=self.embeddings,
                    collection_metadata={"hnsw:space": "cosine"},
                )
            return self._vector_store

    def collection_count(self, tenant_id: str | None = None) -> int:
        """Return indexed chunk count without eagerly loading PyTorch embeddings."""
        if tenant_id is not None:
            return self.bm25_store.count_for_tenant(tenant_id)
        if self._vector_store is not None:
            try:
                return int(self._vector_store._collection.count())
            except Exception:
                pass
        if self.bm25_store.size > 0:
            return self.bm25_store.size
        try:
            coll = self.chroma_client.get_or_create_collection(
                self.settings.chroma_collection_name
            )
            return int(coll.count())
        except Exception:
            return self.bm25_store.size

    def _delete_chroma_where(self, where: dict[str, Any]) -> None:
        try:
            self.vector_store._collection.delete(where=where)
        except Exception:
            pass

    def delete_source(self, source: str, tenant_id: str = "default") -> None:
        """Delete a single document's chunks for a given tenant from both ChromaDB and BM25."""
        self._delete_chroma_where({"$and": [{"tenant_id": tenant_id}, {"source": source}]})
        remaining = [
            d
            for d in self.bm25_store.documents
            if not (
                str(d.metadata.get("tenant_id", "default")) == tenant_id
                and str(d.metadata.get("source", "")) == source
            )
        ]
        self.bm25_store.build(remaining)

    def ingest_documents(
        self,
        documents: list[Document],
        reset: bool = False,
        tenant_id: str = "default",
    ) -> int:
        """Index chunked documents into both ChromaDB and BM25Store with tenant scoping."""
        with self._lock:
            if reset:
                if tenant_id == "default" and self.bm25_store.count_for_tenant("default") == self.bm25_store.size:
                    try:
                        self.vector_store.delete_collection()
                    except Exception:
                        pass
                    self._vector_store = None
                    self.bm25_store.build([])
                else:
                    self._delete_chroma_where({"tenant_id": tenant_id})
                    remaining = [
                        d
                        for d in self.bm25_store.documents
                        if str(d.metadata.get("tenant_id", "default")) != tenant_id
                    ]
                    self.bm25_store.build(remaining)

            if not documents:
                return 0

            for doc in documents:
                doc.metadata.setdefault("tenant_id", tenant_id)

            ids = [
                str(doc.metadata.get("chunk_id") or f"{tenant_id}::doc-{i}")
                for i, doc in enumerate(documents)
            ]
            self.vector_store.add_documents(documents=documents, ids=ids)

            existing_by_id = {
                str(d.metadata.get("chunk_id") or f"existing-{idx}"): d
                for idx, d in enumerate(self.bm25_store.documents)
            }
            for cid, doc in zip(ids, documents):
                existing_by_id[cid] = doc
            self.bm25_store.build(list(existing_by_id.values()))
            return len(documents)

    def ingest_file(
        self,
        file_path: Path | str,
        tenant_id: str = "default",
        use_parent_child: bool = True,
    ) -> int:
        """Load, table-parse, parent-child split, and upsert a single file for a tenant."""
        resolved = Path(file_path)
        self.delete_source(resolved.name, tenant_id=tenant_id)
        chunks = load_and_split_file(
            resolved,
            chunk_size=self.settings.child_chunk_size if use_parent_child else self.settings.chunk_size,
            chunk_overlap=self.settings.child_chunk_overlap if use_parent_child else self.settings.chunk_overlap,
            tenant_id=tenant_id,
            use_parent_child=use_parent_child,
        )
        return self.ingest_documents(chunks, reset=False, tenant_id=tenant_id)

    def ingest_directory(
        self,
        directory: Path | str | None = None,
        reset: bool = True,
        tenant_id: str = "default",
        use_parent_child: bool = False,
    ) -> int:
        """Load, split, and index all documents from a directory for a tenant."""
        target = Path(directory) if directory else self.settings.resolve_path(self.settings.documents_dir)
        chunks = load_and_split_directory(
            target,
            chunk_size=self.settings.child_chunk_size if use_parent_child else self.settings.chunk_size,
            chunk_overlap=self.settings.child_chunk_overlap if use_parent_child else self.settings.chunk_overlap,
            tenant_id=tenant_id,
            use_parent_child=use_parent_child,
            parent_chunk_size=self.settings.parent_chunk_size,
            parent_chunk_overlap=self.settings.parent_chunk_overlap,
        )
        return self.ingest_documents(chunks, reset=reset, tenant_id=tenant_id)

    def _dense_search(
        self, query: str, k: int, tenant_id: str | None = None
    ) -> list[tuple[Document, float]]:
        count = self.collection_count(tenant_id=tenant_id)
        if count == 0:
            return []
        where_filter = {"tenant_id": tenant_id} if tenant_id is not None else None
        try:
            results = self.vector_store.similarity_search_with_score(
                query, k=min(k, count), filter=where_filter
            )
        except Exception:
            results = self.vector_store.similarity_search_with_score(query, k=min(k, count))
            if tenant_id is not None:
                results = [
                    (doc, dist)
                    for doc, dist in results
                    if str(doc.metadata.get("tenant_id", "default")) == tenant_id
                ]
        return [(doc, max(0.0, 1.0 - float(dist) / 2.0)) for doc, dist in results]

    def _sparse_search(
        self, query: str, k: int, tenant_id: str | None = None
    ) -> list[tuple[Document, float]]:
        return self.bm25_store.search(query, k=k, tenant_id=tenant_id)

    def _hybrid_rrf(
        self, query: str, candidate_k: int, tenant_id: str | None = None
    ) -> list[RetrievedChunk]:
        dense_hits = self._dense_search(query, k=candidate_k, tenant_id=tenant_id)
        sparse_hits = self._sparse_search(query, k=candidate_k, tenant_id=tenant_id)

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
                    parent_content=doc.metadata.get("parent_content"),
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
                    parent_content=doc.metadata.get("parent_content"),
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
        tenant_id: str | None = None,
    ) -> list[RetrievedChunk]:
        """Retrieve relevant document chunks using similarity, hybrid, or hybrid_rerank."""
        active_mode: RetrievalMode = mode or self.settings.retrieval_mode
        final_k = k or self.settings.retrieval_final_k
        cand_k = candidate_k or max(self.settings.retrieval_candidate_k, final_k * 2)

        if active_mode == "similarity":
            hits = self._dense_search(query, k=final_k, tenant_id=tenant_id)
            return [
                RetrievedChunk(
                    chunk_id=str(doc.metadata.get("chunk_id") or hash(doc.page_content)),
                    content=doc.page_content,
                    metadata=dict(doc.metadata),
                    dense_score=score,
                    final_score=score,
                    retrieval_stage="similarity",
                    parent_content=doc.metadata.get("parent_content"),
                )
                for doc, score in hits
            ]

        hybrid_candidates = self._hybrid_rrf(query, candidate_k=cand_k, tenant_id=tenant_id)
        if active_mode == "hybrid" or not hybrid_candidates:
            return hybrid_candidates[:final_k]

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

    def retrieve_with_crag(
        self,
        query: str,
        mode: RetrievalMode | None = None,
        k: int | None = None,
        tenant_id: str | None = None,
    ) -> tuple[list[RetrievedChunk], str, str | None]:
        """Corrective RAG: grades retrieval confidence and retries with rewritten keywords if weak."""
        active_mode: RetrievalMode = mode or self.settings.retrieval_mode
        final_k = k or self.settings.retrieval_final_k
        primary = self.retrieve(query=query, mode=active_mode, k=final_k, tenant_id=tenant_id)

        top_rerank = primary[0].rerank_score if primary else None
        needs_rewrite = (
            not primary
            or (
                active_mode == "hybrid_rerank"
                and top_rerank is not None
                and top_rerank < self.settings.crag_rerank_threshold
            )
        )
        if not needs_rewrite:
            confidence = "high" if (top_rerank is None or top_rerank >= 0.0) else "medium"
            return primary, confidence, None

        rewritten = _rewrite_query_for_crag(query)
        if rewritten.lower() == query.lower():
            return primary, ("low" if not primary else "medium"), None

        secondary = self.retrieve(query=rewritten, mode=active_mode, k=final_k, tenant_id=tenant_id)
        merged: dict[str, RetrievedChunk] = {c.chunk_id: c for c in primary}
        for c in secondary:
            if c.chunk_id not in merged or c.final_score > merged[c.chunk_id].final_score:
                merged[c.chunk_id] = c

        combined = sorted(merged.values(), key=lambda c: c.final_score, reverse=True)[:final_k]
        best_after = combined[0].rerank_score if combined else None
        if not combined:
            conf = "low"
        elif best_after is not None and best_after < self.settings.crag_rerank_threshold:
            conf = "low"
        elif best_after is None or best_after >= 0.0:
            conf = "high"
        else:
            conf = "medium"
        return combined, conf, rewritten
