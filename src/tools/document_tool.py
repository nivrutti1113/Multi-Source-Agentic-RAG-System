"""Document retrieval tool wrapping ChromaDB, BM25, Cross-Encoder reranking, tenant isolation, and CRAG."""

from __future__ import annotations

import threading
import uuid
from contextvars import ContextVar
from typing import Callable

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from src.config import RetrievalMode
from src.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk

_ACTIVE_MODE: ContextVar[RetrievalMode | None] = ContextVar("active_retrieval_mode", default=None)
_ACTIVE_TENANT: ContextVar[str | None] = ContextVar("active_tenant_id", default=None)
_LAST_CHUNKS: ContextVar[list[RetrievedChunk] | None] = ContextVar("last_retrieved_chunks", default=None)

_REGISTRY_LOCK = threading.Lock()
_CHUNKS_REGISTRY: dict[str, list[RetrievedChunk]] = {}


def register_chunk_capture() -> tuple[str, list[RetrievedChunk]]:
    """Create a thread-safe chunk capture buffer keyed by an immutable string ID."""
    capture_id = uuid.uuid4().hex
    buf: list[RetrievedChunk] = []
    with _REGISTRY_LOCK:
        _CHUNKS_REGISTRY[capture_id] = buf
    return capture_id, buf


def unregister_chunk_capture(capture_id: str) -> None:
    """Release a chunk capture buffer once an agent turn finishes."""
    with _REGISTRY_LOCK:
        _CHUNKS_REGISTRY.pop(capture_id, None)


def set_retrieval_context(
    mode: RetrievalMode | None,
    tenant_id: str | None = None,
) -> list[RetrievedChunk]:
    """Set per-invocation retrieval mode, tenant scope, and initialize chunk capture list."""
    captured: list[RetrievedChunk] = []
    _ACTIVE_MODE.set(mode)
    _ACTIVE_TENANT.set(tenant_id)
    _LAST_CHUNKS.set(captured)
    return captured


class DocumentSearchInput(BaseModel):
    query: str = Field(
        ...,
        description="Search query targeting uploaded or indexed internal documents and knowledge base files.",
    )
    top_k: int = Field(
        default=4,
        description="Maximum number of top relevant document chunks to return (clamped to 1-10).",
    )


def create_document_search_tool(
    retriever: HybridRetriever,
    mode_resolver: Callable[[], RetrievalMode] | None = None,
) -> BaseTool:
    """Create the document_search LangChain tool bound to a HybridRetriever instance."""

    @tool("document_search", args_schema=DocumentSearchInput)
    def document_search(
        query: str,
        top_k: int = 4,
        config: RunnableConfig = None,  # type: ignore[assignment]
    ) -> str:
        """Search the tenant-isolated local knowledge base using hybrid dense+BM25 retrieval, cross-encoder reranking, and Corrective RAG."""
        top_k = max(1, min(int(top_k), 10))
        cfg = (config or {}).get("configurable", {})
        mode = (
            cfg.get("retrieval_mode")
            or _ACTIVE_MODE.get()
            or (mode_resolver() if mode_resolver else retriever.settings.retrieval_mode)
        )
        tenant_id = cfg.get("tenant_id")
        if tenant_id is None:
            tenant_id = _ACTIVE_TENANT.get()

        chunks, confidence, rewritten = retriever.retrieve_with_crag(
            query=query,
            mode=mode,
            k=top_k,
            tenant_id=tenant_id,
        )

        capture_id = cfg.get("run_capture_id")
        captured: list[RetrievedChunk] | None = None
        if isinstance(capture_id, str):
            with _REGISTRY_LOCK:
                captured = _CHUNKS_REGISTRY.get(capture_id)
        if captured is None:
            captured = _LAST_CHUNKS.get()
        if isinstance(captured, list):
            captured.extend(chunks)

        if not chunks:
            return (
                "No relevant documents were found in the local knowledge base "
                f"(CRAG confidence={confidence}). Ensure documents are ingested or try another source tool."
            )

        formatted_blocks: list[str] = []
        if rewritten:
            formatted_blocks.append(
                f"[CRAG Query Rewrite Applied: '{rewritten}' | Confidence: {confidence}]"
            )

        seen_parents: set[str] = set()
        for idx, chunk in enumerate(chunks, start=1):
            source = chunk.metadata.get("source", "unknown")
            page = chunk.metadata.get("page", 1)
            parent_id = str(chunk.metadata.get("parent_id", ""))

            score_parts = [f"stage={chunk.retrieval_stage}", f"crag={confidence}"]
            if chunk.rerank_score is not None:
                score_parts.append(f"rerank={chunk.rerank_score:.4f}")
            elif chunk.rrf_score is not None:
                score_parts.append(f"rrf={chunk.rrf_score:.4f}")
            elif chunk.dense_score is not None:
                score_parts.append(f"dense={chunk.dense_score:.4f}")

            body = chunk.content
            if chunk.parent_content and parent_id and parent_id not in seen_parents:
                seen_parents.add(parent_id)
                body = chunk.parent_content

            header = f"[{idx}] Source: {source} (Page {page}) | {', '.join(score_parts)}"
            formatted_blocks.append(f"{header}\n{body}")

        return "\n\n---\n\n".join(formatted_blocks)

    return document_search
