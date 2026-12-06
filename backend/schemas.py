"""Pydantic request and response schemas for the FastAPI backend."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RetrievalMode = Literal["similarity", "hybrid", "hybrid_rerank"]


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=120)
    workspace_name: str = Field(default="My AI Workspace", min_length=1, max_length=120)
    seed_sample_docs: bool = True


class LoginRequest(BaseModel):
    email: str
    password: str


class TenantOut(BaseModel):
    id: str
    name: str
    slug: str
    plan: str
    monthly_query_limit: int
    monthly_doc_limit: int
    queries_used: int


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    tenant: TenantOut


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ThreadCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", max_length=200)


class ThreadOut(BaseModel):
    thread_id: str
    title: str
    message_count: int
    created_at: str
    updated_at: str


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=8000)
    thread_id: str | None = None
    retrieval_mode: RetrievalMode = "hybrid_rerank"


class DocumentOut(BaseModel):
    id: str
    filename: str
    file_size: int
    chunk_count: int
    status: str
    error_message: str
    job_id: str
    created_at: str


class BillingUpgradeRequest(BaseModel):
    plan: Literal["free", "pro", "enterprise"]


class EvaluationRunRequest(BaseModel):
    retrieval_only: bool = True


class TelemetryResponse(BaseModel):
    total_runs: int
    p50_seconds: float
    p95_seconds: float
    mean_seconds: float
    success_rate: float
    tool_counts: dict[str, int]
    recent_runs: list[dict[str, Any]]
    langsmith: dict[str, Any] | None
    quota: dict[str, Any]
