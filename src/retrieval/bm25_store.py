"""Persistent tenant-aware BM25 sparse retrieval index backed by rank-bm25 and JSON storage."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """Tokenize text into normalized lowercase alphanumeric/hyphenated terms."""
    return _TOKEN_RE.findall(text.lower())


class BM25Store:
    """Sparse keyword retriever using BM25Okapi with disk persistence and tenant filtering."""

    def __init__(self, index_path: Path | str | None = None) -> None:
        self.index_path = Path(index_path) if index_path else None
        self.documents: list[Document] = []
        self._tokenized_corpus: list[list[str]] = []
        self._bm25: BM25Okapi | None = None

        if self.index_path and self.index_path.exists():
            self.load()

    @property
    def size(self) -> int:
        return len(self.documents)

    def count_for_tenant(self, tenant_id: str | None = None) -> int:
        if not tenant_id:
            return len(self.documents)
        return sum(
            1
            for d in self.documents
            if str(d.metadata.get("tenant_id", "default")) == tenant_id
        )

    def sources_for_tenant(self, tenant_id: str | None = None) -> list[str]:
        return sorted(
            {
                str(d.metadata.get("source"))
                for d in self.documents
                if d.metadata.get("source")
                and (
                    tenant_id is None
                    or str(d.metadata.get("tenant_id", "default")) == tenant_id
                )
            }
        )

    def build(self, documents: list[Document]) -> None:
        """Build BM25 index from documents and persist to disk if configured."""
        self.documents = list(documents)
        self._tokenized_corpus = [tokenize(doc.page_content) for doc in self.documents]
        self._bm25 = (
            BM25Okapi(self._tokenized_corpus) if self._tokenized_corpus else None
        )
        if self.index_path:
            self.save()

    def save(self) -> None:
        """Persist document contents and metadata to JSON."""
        if not self.index_path:
            return
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        payload: list[dict[str, Any]] = [
            {"page_content": doc.page_content, "metadata": doc.metadata}
            for doc in self.documents
        ]
        self.index_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load(self) -> None:
        """Load documents from disk and rebuild the in-memory BM25Okapi index."""
        if not self.index_path or not self.index_path.exists():
            return
        raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        self.documents = [
            Document(page_content=item["page_content"], metadata=item.get("metadata", {}))
            for item in raw
        ]
        self._tokenized_corpus = [tokenize(doc.page_content) for doc in self.documents]
        self._bm25 = (
            BM25Okapi(self._tokenized_corpus) if self._tokenized_corpus else None
        )

    def search(
        self, query: str, k: int = 10, tenant_id: str | None = None
    ) -> list[tuple[Document, float]]:
        """Return top-k (Document, bm25_score) pairs sorted descending, optionally filtered by tenant_id."""
        if not self._bm25 or not self.documents:
            return []
        query_tokens = tokenize(query)
        if not query_tokens:
            return []

        query_set = set(query_tokens)
        scores = self._bm25.get_scores(query_tokens)

        candidates: list[tuple[int, float, int]] = []
        for i, doc_tokens in enumerate(self._tokenized_corpus):
            if tenant_id is not None:
                doc_tenant = str(self.documents[i].metadata.get("tenant_id", "default"))
                if doc_tenant != tenant_id:
                    continue
            overlap = len(query_set.intersection(doc_tokens))
            bm25_score = float(scores[i])
            if overlap > 0 or bm25_score > 0.0:
                effective_score = bm25_score if bm25_score > 0.0 else float(overlap) * 1e-3
                candidates.append((i, effective_score, overlap))

        candidates.sort(key=lambda item: (item[1], item[2]), reverse=True)
        return [(self.documents[i], score) for i, score, _ in candidates[:k]]
