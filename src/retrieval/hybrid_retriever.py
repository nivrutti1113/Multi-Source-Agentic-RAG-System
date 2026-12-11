"""Hybrid retriever with ChromaDB dense search, BM25 sparse search, RRF fusion, Cross-Encoder reranking, parent-child expansion, tenant isolation, and CRAG."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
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
        self._qdrant_client: Any = None
        self._qdrant_ready: bool = False
        self._rehydrated: bool = False
        self._lock = threading.RLock()
        self._retrieve_cache: dict[tuple[str | None, str, int, str], tuple[float, list[RetrievedChunk]]] = {}
        self.bm25_store = BM25Store(index_path=self.bm25_path)

    @property
    def use_qdrant(self) -> bool:
        return bool(self.settings.qdrant_url.strip())

    @staticmethod
    def _qdrant_point_id(chunk_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))

    @property
    def qdrant_client(self) -> Any:
        with self._lock:
            if self._qdrant_client is None:
                from qdrant_client import QdrantClient

                self._qdrant_client = QdrantClient(
                    url=self.settings.qdrant_url.strip(),
                    api_key=self.settings.qdrant_api_key.strip() or None,
                    timeout=30.0,
                )
            if not self._qdrant_ready:
                from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

                coll = self.settings.qdrant_collection_name
                if not self._qdrant_client.collection_exists(coll):
                    dim = len(self.embeddings.embed_query("dimension probe"))
                    self._qdrant_client.create_collection(
                        collection_name=coll,
                        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
                    )
                for field_name in ("tenant_id", "source"):
                    try:
                        self._qdrant_client.create_payload_index(
                            collection_name=coll,
                            field_name=field_name,
                            field_schema=PayloadSchemaType.KEYWORD,
                        )
                    except Exception:
                        pass
                self._qdrant_ready = True
            return self._qdrant_client

    def clear_cache(self) -> None:
        """Clear in-memory retrieval result cache."""
        with self._lock:
            self._retrieve_cache.clear()

    def _sync_chunks_to_db(self, documents: list[Document], ids: list[str], tenant_id: str) -> None:
        """Persist chunk texts + metadata to DATABASE_URL when external DB is configured."""
        if not self.settings.database_url.strip() or not documents:
            return
        from src.db.models import DocumentChunkRecord, get_session_factory

        factory = get_session_factory(self.settings.effective_database_url())
        with factory() as sess:
            for cid, doc in zip(ids, documents):
                meta = dict(doc.metadata)
                sess.merge(
                    DocumentChunkRecord(
                        id=cid,
                        tenant_id=tenant_id,
                        source=str(meta.get("source", "unknown")),
                        page=int(meta.get("page", 1) or 1),
                        content=doc.page_content,
                        metadata_json=json.dumps(meta, default=str),
                    )
                )
            sess.commit()

    def _rehydrate_from_db_if_needed(self) -> None:
        """Restore BM25 (and local Chroma if empty) from DATABASE_URL after stateless restarts."""
        if self._rehydrated or not self.settings.database_url.strip():
            return
        with self._lock:
            if self._rehydrated:
                return
            self._rehydrated = True
            if self.bm25_store.size > 0:
                return
            from sqlalchemy import select

            from src.db.models import DocumentChunkRecord, get_session_factory

            factory = get_session_factory(self.settings.effective_database_url())
            with factory() as sess:
                rows = sess.scalars(select(DocumentChunkRecord)).all()
            if not rows:
                return
            restored_docs: list[Document] = []
            restored_ids: list[str] = []
            for row in rows:
                try:
                    meta = json.loads(row.metadata_json or "{}")
                except Exception:
                    meta = {}
                meta.setdefault("chunk_id", row.id)
                meta.setdefault("tenant_id", row.tenant_id)
                meta.setdefault("source", row.source)
                meta.setdefault("page", row.page)
                restored_docs.append(Document(page_content=row.content, metadata=meta))
                restored_ids.append(row.id)
            self.bm25_store.build(restored_docs)
            if not self.use_qdrant and self.collection_count() == 0:
                try:
                    self.vector_store.add_documents(documents=restored_docs, ids=restored_ids)
                except Exception:
                    pass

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
        self._rehydrate_from_db_if_needed()
        if tenant_id is not None:
            return self.bm25_store.count_for_tenant(tenant_id)
        if self.use_qdrant:
            try:
                res = self.qdrant_client.count(
                    collection_name=self.settings.qdrant_collection_name,
                    exact=True,
                )
                return int(res.count)
            except Exception:
                return self.bm25_store.size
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

    def _delete_qdrant_where(self, tenant_id: str, source: str | None = None) -> None:
        try:
            from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue

            conditions = [FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))]
            if source is not None:
                conditions.append(FieldCondition(key="source", match=MatchValue(value=source)))
            self.qdrant_client.delete(
                collection_name=self.settings.qdrant_collection_name,
                points_selector=FilterSelector(filter=Filter(must=conditions)),
            )
        except Exception:
            pass

    def delete_source(self, source: str, tenant_id: str = "default") -> None:
        """Delete a single document's chunks for a given tenant from vector store, BM25, and DB."""
        with self._lock:
            self.clear_cache()
            if self.use_qdrant:
                self._delete_qdrant_where(tenant_id=tenant_id, source=source)
            else:
                self._delete_chroma_where({"$and": [{"tenant_id": tenant_id}, {"source": source}]})
            if self.settings.database_url.strip():
                from sqlalchemy import delete as sql_delete

                from src.db.models import DocumentChunkRecord, get_session_factory

                factory = get_session_factory(self.settings.effective_database_url())
                with factory() as sess:
                    sess.execute(
                        sql_delete(DocumentChunkRecord).where(
                            DocumentChunkRecord.tenant_id == tenant_id,
                            DocumentChunkRecord.source == source,
                        )
                    )
                    sess.commit()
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
        """Index chunked documents into vector store (Qdrant/Chroma), BM25Store, and optional DB."""
        with self._lock:
            self.clear_cache()
            if reset:
                if self.use_qdrant:
                    self._delete_qdrant_where(tenant_id=tenant_id)
                elif tenant_id == "default" and self.bm25_store.count_for_tenant("default") == self.bm25_store.size:
                    try:
                        self.vector_store.delete_collection()
                    except Exception:
                        pass
                    self._vector_store = None
                else:
                    self._delete_chroma_where({"tenant_id": tenant_id})

                if self.settings.database_url.strip():
                    from sqlalchemy import delete as sql_delete

                    from src.db.models import DocumentChunkRecord, get_session_factory

                    factory = get_session_factory(self.settings.effective_database_url())
                    with factory() as sess:
                        sess.execute(
                            sql_delete(DocumentChunkRecord).where(
                                DocumentChunkRecord.tenant_id == tenant_id
                            )
                        )
                        sess.commit()

                if tenant_id == "default" and self.bm25_store.count_for_tenant("default") == self.bm25_store.size:
                    self.bm25_store.build([])
                else:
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
            if self.use_qdrant:
                from qdrant_client.models import PointStruct

                vectors = self.embeddings.embed_documents([d.page_content for d in documents])
                points = [
                    PointStruct(
                        id=self._qdrant_point_id(cid),
                        vector=vec,
                        payload={
                            "chunk_id": cid,
                            "tenant_id": tenant_id,
                            "source": str(doc.metadata.get("source", "unknown")),
                            "page": int(doc.metadata.get("page", 1) or 1),
                            "content": doc.page_content,
                            "metadata": dict(doc.metadata),
                        },
                    )
                    for cid, doc, vec in zip(ids, documents, vectors)
                ]
                self.qdrant_client.upsert(
                    collection_name=self.settings.qdrant_collection_name,
                    points=points,
                )
            else:
                batch_size = 500
                for start in range(0, len(documents), batch_size):
                    self.vector_store.add_documents(
                        documents=documents[start : start + batch_size],
                        ids=ids[start : start + batch_size],
                    )

            self._sync_chunks_to_db(documents, ids, tenant_id=tenant_id)

            existing_by_id = {
                str(d.metadata.get("chunk_id") or f"existing-{idx}"): d
                for idx, d in enumerate(self.bm25_store.documents)
            }
            for cid, doc in zip(ids, documents):
                existing_by_id[cid] = doc
            self.bm25_store.build(list(existing_by_id.values()))
            self._rehydrated = True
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
        if self.use_qdrant:
            from qdrant_client.models import FieldCondition, Filter, MatchValue

            q_vec = self.embeddings.embed_query(query)
            q_filter = (
                Filter(must=[FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))])
                if tenant_id is not None
                else None
            )
            resp = self.qdrant_client.query_points(
                collection_name=self.settings.qdrant_collection_name,
                query=q_vec,
                query_filter=q_filter,
                limit=min(k, count),
                with_payload=True,
            )
            hits: list[tuple[Document, float]] = []
            for pt in resp.points:
                payload = dict(pt.payload or {})
                meta = dict(payload.get("metadata") or {})
                meta.setdefault("chunk_id", payload.get("chunk_id", str(pt.id)))
                meta.setdefault("tenant_id", payload.get("tenant_id", tenant_id or "default"))
                meta.setdefault("source", payload.get("source", "unknown"))
                meta.setdefault("page", payload.get("page", 1))
                hits.append(
                    (
                        Document(page_content=str(payload.get("content", "")), metadata=meta),
                        max(0.0, float(pt.score)),
                    )
                )
            return hits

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
        self._rehydrate_from_db_if_needed()
        return self.bm25_store.search(query, k=k, tenant_id=tenant_id)

    def _predict_rerank_scores(self, pairs: list[tuple[str, str]]) -> list[float]:
        """Run cross-encoder scoring inside torch.inference_mode with fast batch inference."""
        reranker = self.reranker
        try:
            import torch

            with torch.inference_mode():
                try:
                    raw = reranker.predict(pairs, batch_size=16, show_progress_bar=False)
                except TypeError:
                    raw = reranker.predict(pairs)
        except Exception:
            raw = reranker.predict(pairs)
        return [float(s) for s in raw]

    def _should_skip_adaptive_rerank(self, candidates: list[RetrievedChunk]) -> bool:
        """Skip cross-encoder when hybrid RRF already shows strong dual-index agreement & lead."""
        if not self.settings.adaptive_rerank or not candidates:
            return False
        top1 = candidates[0]
        dense_ok = (top1.dense_score or 0.0) >= self.settings.adaptive_rerank_dense_threshold
        sparse_ok = (top1.sparse_score or 0.0) >= 6.0
        if not (dense_ok and sparse_ok):
            return False
        if len(candidates) == 1:
            return True
        top_rrf = top1.rrf_score or 0.0
        second_rrf = candidates[1].rrf_score or 0.0
        margin = (top_rrf - second_rrf) / max(top_rrf, 1e-9)
        return margin >= 0.15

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
        use_cache: bool = True,
    ) -> list[RetrievedChunk]:
        """Retrieve relevant document chunks using similarity, hybrid, or optimized hybrid_rerank."""
        active_mode: RetrievalMode = mode or self.settings.retrieval_mode
        final_k = k or self.settings.retrieval_final_k
        cand_k = candidate_k or max(self.settings.retrieval_candidate_k, final_k * 2)
        ttl = max(0, self.settings.retrieval_cache_ttl_seconds)
        cache_key = (tenant_id, active_mode, final_k, " ".join(query.strip().lower().split()))

        if use_cache and ttl > 0:
            with self._lock:
                cached = self._retrieve_cache.get(cache_key)
                if cached is not None and (time.monotonic() - cached[0]) <= ttl:
                    return [
                        RetrievedChunk(
                            chunk_id=c.chunk_id,
                            content=c.content,
                            metadata=dict(c.metadata),
                            dense_score=c.dense_score,
                            sparse_score=c.sparse_score,
                            rrf_score=c.rrf_score,
                            rerank_score=c.rerank_score,
                            final_score=c.final_score,
                            retrieval_stage=c.retrieval_stage,
                            parent_content=c.parent_content,
                        )
                        for c in cached[1]
                    ]

        if active_mode == "similarity":
            hits = self._dense_search(query, k=final_k, tenant_id=tenant_id)
            out = [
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
        else:
            hybrid_candidates = self._hybrid_rrf(query, candidate_k=cand_k, tenant_id=tenant_id)
            if active_mode == "hybrid" or not hybrid_candidates:
                out = hybrid_candidates[:final_k]
            elif self._should_skip_adaptive_rerank(hybrid_candidates):
                for chunk in hybrid_candidates[:final_k]:
                    chunk.retrieval_stage = "hybrid_rerank"
                    chunk.final_score = chunk.dense_score or chunk.final_score
                out = hybrid_candidates[:final_k]
            else:
                pool_k = min(len(hybrid_candidates), max(final_k, self.settings.rerank_candidate_k))
                rerank_pool = hybrid_candidates[:pool_k]
                max_chars = max(128, self.settings.rerank_max_chars)
                pairs = [(query, chunk.content[:max_chars]) for chunk in rerank_pool]
                scores = self._predict_rerank_scores(pairs)
                for chunk, r_score in zip(rerank_pool, scores):
                    chunk.rerank_score = r_score
                    chunk.final_score = r_score
                    chunk.retrieval_stage = "hybrid_rerank"

                reranked = sorted(
                    rerank_pool,
                    key=lambda c: c.rerank_score if c.rerank_score is not None else -1e9,
                    reverse=True,
                )
                out = reranked[:final_k]

        if use_cache and ttl > 0 and out:
            with self._lock:
                if len(self._retrieve_cache) >= 128:
                    self._retrieve_cache.clear()
                self._retrieve_cache[cache_key] = (time.monotonic(), out)
        return out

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
