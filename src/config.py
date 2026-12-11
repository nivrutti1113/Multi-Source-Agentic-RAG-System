"""Centralized configuration for the Multi-Source Agentic RAG System."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)
# Avoid flaky Xet CAS reconstruction errors on Windows networks unless explicitly enabled
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

RetrievalMode = Literal["similarity", "hybrid", "hybrid_rerank"]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM / Groq
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_MODEL")
    groq_fallback_model: str = Field(
        default="openai/gpt-oss-20b", alias="GROQ_FALLBACK_MODEL"
    )
    groq_eval_model: str = Field(default="openai/gpt-oss-120b", alias="GROQ_EVAL_MODEL")
    groq_temperature: float = Field(default=0.1, alias="GROQ_TEMPERATURE")

    # Web Search
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")

    # LangSmith
    langchain_tracing_v2: str = Field(default="true", alias="LANGCHAIN_TRACING_V2")
    langchain_api_key: str = Field(default="", alias="LANGCHAIN_API_KEY")
    langchain_project: str = Field(
        default="multi-source-agentic-rag", alias="LANGCHAIN_PROJECT"
    )
    langchain_endpoint: str = Field(
        default="https://api.smith.langchain.com", alias="LANGCHAIN_ENDPOINT"
    )

    # Embeddings & Cross-Encoder
    embedding_model: str = Field(
        default="BAAI/bge-small-en-v1.5", alias="EMBEDDING_MODEL"
    )
    cross_encoder_model: str = Field(
        default="cross-encoder/ms-marco-MiniLM-L-6-v2", alias="CROSS_ENCODER_MODEL"
    )

    # Storage paths
    chroma_persist_dir: Path = Field(
        default=PROJECT_ROOT / "data" / "chroma_db", alias="CHROMA_PERSIST_DIR"
    )
    chroma_collection_name: str = Field(
        default="multi_source_rag_docs", alias="CHROMA_COLLECTION_NAME"
    )
    documents_dir: Path = Field(
        default=PROJECT_ROOT / "data" / "documents", alias="DOCUMENTS_DIR"
    )
    tenants_dir: Path = Field(
        default=PROJECT_ROOT / "data" / "tenants", alias="TENANTS_DIR"
    )
    sqlite_db_path: Path = Field(
        default=PROJECT_ROOT / "data" / "checkpoints" / "conversations.db",
        alias="SQLITE_DB_PATH",
    )
    telemetry_db_path: Path = Field(
        default=PROJECT_ROOT / "data" / "checkpoints" / "telemetry.db",
        alias="TELEMETRY_DB_PATH",
    )

    # Retrieval tuning (Parent-Child + CRAG)
    chunk_size: int = Field(default=800, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=150, alias="CHUNK_OVERLAP")
    parent_chunk_size: int = Field(default=1600, alias="PARENT_CHUNK_SIZE")
    parent_chunk_overlap: int = Field(default=200, alias="PARENT_CHUNK_OVERLAP")
    child_chunk_size: int = Field(default=450, alias="CHILD_CHUNK_SIZE")
    child_chunk_overlap: int = Field(default=80, alias="CHILD_CHUNK_OVERLAP")
    retrieval_mode: RetrievalMode = Field(default="hybrid_rerank", alias="RETRIEVAL_MODE")
    retrieval_candidate_k: int = Field(default=12, alias="RETRIEVAL_CANDIDATE_K")
    retrieval_final_k: int = Field(default=4, alias="RETRIEVAL_FINAL_K")
    rerank_candidate_k: int = Field(default=10, alias="RERANK_CANDIDATE_K")
    rerank_max_chars: int = Field(default=800, alias="RERANK_MAX_CHARS")
    adaptive_rerank: bool = Field(default=True, alias="ADAPTIVE_RERANK")
    adaptive_rerank_dense_threshold: float = Field(
        default=0.78, alias="ADAPTIVE_RERANK_DENSE_THRESHOLD"
    )
    retrieval_cache_ttl_seconds: int = Field(
        default=60, alias="RETRIEVAL_CACHE_TTL_SECONDS"
    )
    rrf_k: int = Field(default=60, alias="RRF_K")
    dense_weight: float = Field(default=0.50, alias="DENSE_WEIGHT")
    sparse_weight: float = Field(default=0.50, alias="SPARSE_WEIGHT")
    crag_rerank_threshold: float = Field(default=-2.5, alias="CRAG_RERANK_THRESHOLD")

    # Optional Cloud Vector Store (Qdrant Free Tier / Managed)
    qdrant_url: str = Field(default="", alias="QDRANT_URL")
    qdrant_api_key: str = Field(default="", alias="QDRANT_API_KEY")
    qdrant_collection_name: str = Field(
        default="multi_source_rag_docs", alias="QDRANT_COLLECTION_NAME"
    )

    # Production API, Multi-Tenancy, Auth & Rate Limiting
    database_url: str = Field(default="", alias="DATABASE_URL")
    redis_url: str = Field(default="", alias="REDIS_URL")
    jwt_secret_key: str = Field(
        default="dev-local-jwt-secret-change-in-production-32chars",
        alias="JWT_SECRET_KEY",
    )
    jwt_expire_minutes: int = Field(default=1440, alias="JWT_EXPIRE_MINUTES")
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        alias="CORS_ORIGINS",
    )
    rate_limit_rpm: int = Field(default=30, alias="RATE_LIMIT_RPM")

    def effective_database_url(self) -> str:
        """Return configured DATABASE_URL (normalized for psycopg if needed) or embedded SQLite app DB."""
        raw = self.database_url.strip()
        if raw:
            if raw.startswith("postgres://"):
                raw = "postgresql://" + raw[len("postgres://") :]
            if raw.startswith("postgresql://"):
                import importlib.util

                if importlib.util.find_spec("psycopg") is not None:
                    raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
            return raw
        app_db = self.resolve_path(self.sqlite_db_path).parent / "app.db"
        return f"sqlite:///{app_db.as_posix()}"

    def resolve_path(self, path: Path) -> Path:
        """Resolve relative paths against the project root."""
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    def ensure_directories(self) -> None:
        """Create required local storage directories if they do not exist."""
        self.resolve_path(self.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
        self.resolve_path(self.documents_dir).mkdir(parents=True, exist_ok=True)
        self.resolve_path(self.tenants_dir).mkdir(parents=True, exist_ok=True)
        self.resolve_path(self.sqlite_db_path).parent.mkdir(parents=True, exist_ok=True)
        self.resolve_path(self.telemetry_db_path).parent.mkdir(parents=True, exist_ok=True)
        (PROJECT_ROOT / "reports").mkdir(parents=True, exist_ok=True)

    def configure_langsmith_env(self) -> bool:
        """Propagate LangSmith settings into process environment variables."""
        if not self.langchain_api_key:
            os.environ["LANGCHAIN_TRACING_V2"] = "false"
            return False

        os.environ["LANGCHAIN_TRACING_V2"] = self.langchain_tracing_v2
        os.environ["LANGCHAIN_API_KEY"] = self.langchain_api_key
        os.environ["LANGCHAIN_PROJECT"] = self.langchain_project
        os.environ["LANGCHAIN_ENDPOINT"] = self.langchain_endpoint
        return self.langchain_tracing_v2.lower() == "true"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance with directories initialized."""
    settings = Settings()
    settings.ensure_directories()
    return settings
