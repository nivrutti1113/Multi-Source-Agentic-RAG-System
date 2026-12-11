"""Shared pytest fixtures for real integration tests."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def real_models():
    """Load real HuggingFace BAAI/bge-small-en-v1.5 and CrossEncoder once per test session."""
    try:
        from langchain_huggingface import HuggingFaceEmbeddings
        from sentence_transformers import CrossEncoder

        embeddings = HuggingFaceEmbeddings(
            model_name="BAAI/bge-small-en-v1.5",
            model_kwargs={"local_files_only": True, "device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        reranker = CrossEncoder(
            "cross-encoder/ms-marco-MiniLM-L-6-v2",
            local_files_only=True,
            device="cpu",
        )
        return embeddings, reranker
    except Exception as exc:
        pytest.skip(f"Local HF models not cached for real integration tests: {exc}")
