"""Document retrieval tool wrapping ChromaDB, BM25, and Cross-Encoder reranking."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Callable

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from src.config import RetrievalMode
from src.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk

_ACTIVE_MODE: ContextVar[RetrievalMode | None] = ContextVar("active_retrieval_mode", default=None)
_LAST_CHUNKS: ContextVar[list[RetrievedChunk] | None] = ContextVar("last_retrieved_chunks", default=None)


def set_retrieval_context(mode: RetrievalMode | None) -> list[RetrievedChunk]:
    """Set per-invocation retrieval mode and initialize chunk capture list."""
    captured: list[RetrievedChunk] = []
    _ACTIVE_MODE.set(mode)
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
    def document_search(query: str, top_k: int = 4) -> str:
        """Search the local knowledge base documents using hybrid dense+BM25 retrieval and cross-encoder reranking."""
        top_k = max(1, min(int(top_k), 10))
        mode = _ACTIVE_MODE.get() or (
            mode_resolver() if mode_resolver else retriever.settings.retrieval_mode
        )
        chunks = retriever.retrieve(query=query, mode=mode, k=top_k)
        captured = _LAST_CHUNKS.get()
        if captured is not None:
            captured.extend(chunks)

        if not chunks:
            return (
                "No relevant documents were found in the local knowledge base. "
                "Ensure documents are ingested or try another source tool."
            )

        formatted_blocks: list[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            source = chunk.metadata.get("source", "unknown")
            page = chunk.metadata.get("page", 1)
            score_parts = [f"stage={chunk.retrieval_stage}"]
            if chunk.rerank_score is not None:
                score_parts.append(f"rerank={chunk.rerank_score:.4f}")
            elif chunk.rrf_score is not None:
                score_parts.append(f"rrf={chunk.rrf_score:.4f}")
            elif chunk.dense_score is not None:
                score_parts.append(f"dense={chunk.dense_score:.4f}")

            header = f"[{idx}] Source: {source} (Page {page}) | {', '.join(score_parts)}"
            formatted_blocks.append(f"{header}\n{chunk.content}")

        return "\n\n---\n\n".join(formatted_blocks)

    return document_search
