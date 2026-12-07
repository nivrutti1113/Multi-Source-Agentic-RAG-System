"""Production FastAPI application with JWT auth, multi-tenant isolation, SSE streaming, background ingestion, RAGAS, and telemetry."""

from __future__ import annotations

import json
import re
import shutil
import statistics
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.schemas import (
    AuthResponse,
    BillingUpgradeRequest,
    ChatRequest,
    DocumentOut,
    EvaluationRunRequest,
    LoginRequest,
    RegisterRequest,
    TelemetryResponse,
    TenantOut,
    ThreadCreateRequest,
    ThreadOut,
    UserOut,
)
from src.agent.graph import MultiSourceAgenticRAG
from src.config import PROJECT_ROOT, Settings, get_settings
from src.db.models import (
    BillingEvent,
    DocumentRecord,
    Tenant,
    ThreadRecord,
    UsageEvent,
    User,
    get_db,
    get_session_factory,
    init_db,
)
from src.observability.langsmith_utils import fetch_langsmith_stats
from src.retrieval.ingest import SUPPORTED_EXTENSIONS
from src.security.auth import (
    create_access_token,
    get_current_user,
    get_workspace_user,
    hash_password,
    verify_password,
)
from src.security.rate_limit import PLAN_LIMITS, enforce_rate_limit, enforce_tenant_quota


@lru_cache(maxsize=1)
def get_agent() -> MultiSourceAgenticRAG:
    settings = get_settings()
    return MultiSourceAgenticRAG(settings=settings)


def _tenant_docs_dir(settings: Settings, tenant_id: str) -> Path:
    if tenant_id == "default":
        path = settings.resolve_path(settings.documents_dir)
    else:
        path = settings.resolve_path(settings.tenants_dir) / tenant_id / "documents"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _serialize_user(user: User, tenant: Tenant) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        tenant=TenantOut(
            id=tenant.id,
            name=tenant.name,
            slug=tenant.slug,
            plan=tenant.plan,
            monthly_query_limit=tenant.monthly_query_limit,
            monthly_doc_limit=tenant.monthly_doc_limit,
            queries_used=tenant.queries_used,
        ),
    )


def _serialize_doc(doc: DocumentRecord) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        filename=doc.filename,
        file_size=doc.file_size,
        chunk_count=doc.chunk_count,
        status=doc.status,
        error_message=doc.error_message,
        job_id=doc.job_id,
        created_at=doc.created_at.isoformat() if doc.created_at else "",
    )


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (cleaned or "workspace")[:48] + f"-{uuid.uuid4().hex[:6]}"


def _process_ingestion_job(doc_id: str, file_path: str, tenant_id: str) -> None:
    """Background worker extracting tables/text, building parent-child chunks, and indexing per tenant."""
    factory = get_session_factory()
    db = factory()
    try:
        record = db.get(DocumentRecord, doc_id)
        if not record:
            return
        record.status = "processing"
        db.commit()

        agent = get_agent()
        chunks_added = agent.retriever.ingest_file(
            file_path=file_path,
            tenant_id=tenant_id,
            use_parent_child=True,
        )
        record.chunk_count = chunks_added
        record.status = "indexed"
        record.error_message = ""
        db.commit()
    except Exception as exc:
        record = db.get(DocumentRecord, doc_id)
        if record:
            record.status = "failed"
            record.error_message = str(exc)[:500]
            db.commit()
    finally:
        db.close()


def _queue_tenant_samples(
    db: Session,
    tenant_id: str,
    settings: Settings,
    background_tasks: BackgroundTasks,
) -> list[DocumentRecord]:
    sample_dir = settings.resolve_path(settings.documents_dir)
    target_dir = _tenant_docs_dir(settings, tenant_id)
    created_records: list[DocumentRecord] = []

    if not sample_dir.exists():
        return created_records

    sample_files = [
        p
        for p in sorted(sample_dir.iterdir())
        if p.is_file() and p.name in {
            "aurora_q4_financial_report.md",
            "rag_architecture_spec.md",
            "security_and_compliance_policy.md",
        }
    ]
    jobs: list[tuple[str, str]] = []
    for src in sample_files:
        dest = target_dir / src.name
        shutil.copy2(src, dest)
        rec = DocumentRecord(
            tenant_id=tenant_id,
            filename=src.name,
            file_size=dest.stat().st_size,
            chunk_count=0,
            status="queued",
        )
        db.add(rec)
        db.flush()
        created_records.append(rec)
        jobs.append((rec.id, str(dest)))
    db.commit()
    for doc_id, dest_path in jobs:
        background_tasks.add_task(_process_ingestion_job, doc_id, dest_path, tenant_id)
    return created_records


def _seed_tenant_samples(db: Session, tenant_id: str, settings: Settings) -> list[DocumentRecord]:
    sample_dir = settings.resolve_path(settings.documents_dir)
    target_dir = _tenant_docs_dir(settings, tenant_id)
    agent = get_agent()
    created_records: list[DocumentRecord] = []

    if not sample_dir.exists():
        return created_records

    sample_files = [
        p
        for p in sorted(sample_dir.iterdir())
        if p.is_file() and p.name in {
            "aurora_q4_financial_report.md",
            "rag_architecture_spec.md",
            "security_and_compliance_policy.md",
        }
    ]
    for src in sample_files:
        dest = target_dir / src.name
        shutil.copy2(src, dest)
        chunk_count = agent.retriever.ingest_file(
            file_path=dest,
            tenant_id=tenant_id,
            use_parent_child=True,
        )
        rec = DocumentRecord(
            tenant_id=tenant_id,
            filename=src.name,
            file_size=dest.stat().st_size,
            chunk_count=chunk_count,
            status="indexed",
        )
        db.add(rec)
        created_records.append(rec)
    db.commit()
    return created_records


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    init_db(settings.effective_database_url())
    yield


app = FastAPI(
    title="Multi-Source Agentic RAG API",
    version="2.0.0",
    description="Production FastAPI + LangGraph + Hybrid Retrieval + Multi-Tenant SaaS API.",
    lifespan=lifespan,
)

_settings = get_settings()
_origins = [o.strip() for o in _settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"^https://[a-zA-Z0-9-]+\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "model": settings.groq_model,
        "fallback_model": settings.groq_fallback_model,
        "retrieval_mode": settings.retrieval_mode,
        "langsmith_enabled": bool(settings.langchain_api_key),
    }


# ---------------- Auth & Workspaces ----------------


@app.post("/api/auth/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> AuthResponse:
    email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    limits = PLAN_LIMITS["free"]
    tenant = Tenant(
        name=payload.workspace_name.strip(),
        slug=_slugify(payload.workspace_name),
        plan="free",
        monthly_query_limit=limits["monthly_query_limit"],
        monthly_doc_limit=limits["monthly_doc_limit"],
    )
    db.add(tenant)
    db.flush()

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role="owner",
        tenant_id=tenant.id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    db.refresh(tenant)

    if payload.seed_sample_docs:
        _queue_tenant_samples(db, tenant.id, get_settings(), background_tasks)

    token = create_access_token(user)
    return AuthResponse(access_token=token, user=_serialize_user(user, tenant))


@app.post("/api/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None
    token = create_access_token(user)
    return AuthResponse(access_token=token, user=_serialize_user(user, tenant))


@app.get("/api/auth/me", response_model=UserOut)
def get_me(
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> UserOut:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None
    return _serialize_user(user, tenant)


# ---------------- Threads & Persistent Memory ----------------


@app.get("/api/threads", response_model=list[ThreadOut])
def list_threads(
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> list[ThreadOut]:
    rows = db.scalars(
        select(ThreadRecord)
        .where(ThreadRecord.tenant_id == user.tenant_id)
        .order_by(ThreadRecord.updated_at.desc())
        .limit(50)
    ).all()
    return [
        ThreadOut(
            thread_id=r.thread_id,
            title=r.title,
            message_count=r.message_count,
            created_at=r.created_at.isoformat() if r.created_at else "",
            updated_at=r.updated_at.isoformat() if r.updated_at else "",
        )
        for r in rows
    ]


@app.post("/api/threads", response_model=ThreadOut, status_code=status.HTTP_201_CREATED)
def create_thread(
    payload: ThreadCreateRequest,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> ThreadOut:
    tid = f"{user.tenant_id}::thr_{uuid.uuid4().hex[:8]}"
    rec = ThreadRecord(
        thread_id=tid,
        tenant_id=user.tenant_id,
        user_id=user.id,
        title=payload.title.strip() or "New Conversation",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return ThreadOut(
        thread_id=rec.thread_id,
        title=rec.title,
        message_count=rec.message_count,
        created_at=rec.created_at.isoformat() if rec.created_at else "",
        updated_at=rec.updated_at.isoformat() if rec.updated_at else "",
    )


@app.get("/api/threads/{thread_id}/messages")
def get_thread_messages(
    thread_id: str,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = db.get(ThreadRecord, thread_id)
    if rec is None or rec.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found.")
    agent = get_agent()
    return {
        "thread_id": thread_id,
        "title": rec.title,
        "messages": agent.get_history(thread_id),
    }


@app.delete("/api/threads/{thread_id}")
def delete_thread(
    thread_id: str,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    rec = db.get(ThreadRecord, thread_id)
    if rec is None or rec.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found.")
    agent = get_agent()
    agent.delete_thread(thread_id)
    db.delete(rec)
    db.commit()
    return {"status": "deleted", "thread_id": thread_id}


# ---------------- Chat & SSE Streaming ----------------


def _ensure_tenant_thread(db: Session, user: User, thread_id: str | None, query: str) -> ThreadRecord:
    if thread_id:
        rec = db.get(ThreadRecord, thread_id)
        if rec is not None:
            if rec.tenant_id != user.tenant_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to thread.")
            return rec
        if "::" in thread_id and not thread_id.startswith(f"{user.tenant_id}::"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to thread.")
    tid = thread_id or f"{user.tenant_id}::thr_{uuid.uuid4().hex[:8]}"
    snippet = " ".join(query.strip().split())
    title = (snippet[:48] + "...") if len(snippet) > 48 else (snippet or "New Conversation")
    rec = ThreadRecord(
        thread_id=tid,
        tenant_id=user.tenant_id,
        user_id=user.id,
        title=title,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


@app.post("/api/chat")
def chat_sync(
    payload: ChatRequest,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None
    settings = get_settings()
    enforce_rate_limit(tenant.id, settings.rate_limit_rpm)
    enforce_tenant_quota(tenant)

    thread_rec = _ensure_tenant_thread(db, user, payload.thread_id, payload.query)
    agent = get_agent()
    res = agent.chat(
        query=payload.query,
        thread_id=thread_rec.thread_id,
        retrieval_mode=payload.retrieval_mode,
        tenant_id=tenant.id,
    )

    if thread_rec.title == "New Conversation":
        snippet = " ".join(payload.query.strip().split())
        thread_rec.title = (snippet[:48] + "...") if len(snippet) > 48 else snippet
    thread_rec.message_count += 2
    tenant.queries_used += 1
    db.add(
        UsageEvent(
            tenant_id=tenant.id,
            user_id=user.id,
            thread_id=thread_rec.thread_id,
            retrieval_mode=res.retrieval_mode,
            model_name=res.model_name,
            latency_seconds=res.latency_seconds,
            tools_used_json=json.dumps(res.tools_used),
            success=1,
        )
    )
    db.commit()

    return {
        "answer": res.answer,
        "thread_id": res.thread_id,
        "retrieval_mode": res.retrieval_mode,
        "tools_used": res.tools_used,
        "tool_calls_detail": [
            {
                "tool_name": tc.tool_name,
                "args": tc.args,
                "output_preview": tc.output_preview,
            }
            for tc in res.tool_calls_detail
        ],
        "retrieved_chunks": [
            {
                "chunk_id": c.chunk_id,
                "source": c.metadata.get("source", "unknown"),
                "page": c.metadata.get("page", 1),
                "stage": c.retrieval_stage,
                "dense_score": c.dense_score,
                "sparse_score": c.sparse_score,
                "rrf_score": c.rrf_score,
                "rerank_score": c.rerank_score,
                "content": c.content[:450],
            }
            for c in res.retrieved_chunks
        ],
        "latency_seconds": res.latency_seconds,
        "model_name": res.model_name,
    }


@app.post("/api/chat/stream")
def chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None
    settings = get_settings()
    enforce_rate_limit(tenant.id, settings.rate_limit_rpm)
    enforce_tenant_quota(tenant)

    thread_rec = _ensure_tenant_thread(db, user, payload.thread_id, payload.query)
    thread_id = thread_rec.thread_id
    tenant_id = tenant.id
    user_id = user.id

    def event_generator():
        agent = get_agent()
        factory = get_session_factory()
        yield f"data: {json.dumps({'type': 'thread', 'thread_id': thread_id})}\n\n"
        try:
            for ev in agent.stream_chat(
                query=payload.query,
                thread_id=thread_id,
                retrieval_mode=payload.retrieval_mode,
                tenant_id=tenant_id,
            ):
                if ev.get("type") == "done":
                    sess = factory()
                    try:
                        t_obj = sess.get(Tenant, tenant_id)
                        thr_obj = sess.get(ThreadRecord, thread_id)
                        if thr_obj:
                            if thr_obj.title == "New Conversation":
                                snippet = " ".join(payload.query.strip().split())
                                thr_obj.title = (snippet[:48] + "...") if len(snippet) > 48 else snippet
                            thr_obj.message_count += 2
                        if t_obj:
                            t_obj.queries_used += 1
                        sess.add(
                            UsageEvent(
                                tenant_id=tenant_id,
                                user_id=user_id,
                                thread_id=thread_id,
                                retrieval_mode=ev.get("retrieval_mode", payload.retrieval_mode),
                                model_name=ev.get("model_name", settings.groq_model),
                                latency_seconds=float(ev.get("latency_seconds", 0.0)),
                                tools_used_json=json.dumps(ev.get("tools_used", [])),
                                success=1,
                            )
                        )
                        sess.commit()
                    finally:
                        sess.close()
                yield f"data: {json.dumps(ev)}\n\n"
        except Exception as exc:
            sess = factory()
            try:
                sess.add(
                    UsageEvent(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        thread_id=thread_id,
                        retrieval_mode=payload.retrieval_mode,
                        model_name=settings.groq_model,
                        latency_seconds=0.0,
                        tools_used_json="[]",
                        success=0,
                    )
                )
                sess.commit()
            finally:
                sess.close()
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------- Tenant-Isolated Documents & Background Ingestion ----------------


@app.get("/api/documents", response_model=list[DocumentOut])
def list_documents(
    background_tasks: BackgroundTasks,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    rows = db.scalars(
        select(DocumentRecord)
        .where(DocumentRecord.tenant_id == user.tenant_id)
        .order_by(DocumentRecord.created_at.desc())
    ).all()

    if user.tenant_id == "default":
        settings = get_settings()
        docs_dir = _tenant_docs_dir(settings, "default")
        agent = get_agent()
        known_names = {r.filename for r in rows}
        added_any = False
        for path in sorted(docs_dir.rglob("*")):
            if (
                path.is_file()
                and path.suffix.lower() in SUPPORTED_EXTENSIONS
                and path.name not in known_names
            ):
                existing_chunks = sum(
                    1
                    for d in agent.retriever.bm25_store.documents
                    if str(d.metadata.get("source", "")) == path.name
                    and str(d.metadata.get("tenant_id", "default")) == "default"
                )
                rec = DocumentRecord(
                    tenant_id="default",
                    filename=path.name,
                    file_size=path.stat().st_size,
                    chunk_count=existing_chunks,
                    status="indexed" if existing_chunks > 0 else "queued",
                )
                db.add(rec)
                db.flush()
                added_any = True
                if existing_chunks == 0:
                    background_tasks.add_task(
                        _process_ingestion_job, rec.id, str(path), "default"
                    )
        if added_any:
            db.commit()
            rows = db.scalars(
                select(DocumentRecord)
                .where(DocumentRecord.tenant_id == user.tenant_id)
                .order_by(DocumentRecord.created_at.desc())
            ).all()

    return [_serialize_doc(r) for r in rows]


@app.post("/api/documents/upload", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None

    existing_count = len(
        db.scalars(select(DocumentRecord.id).where(DocumentRecord.tenant_id == tenant.id)).all()
    )
    if existing_count >= tenant.monthly_doc_limit:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Document limit ({tenant.monthly_doc_limit}) reached on '{tenant.plan}' plan.",
        )

    filename = Path(file.filename or "upload.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{suffix}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    raw_bytes = await file.read()
    settings = get_settings()
    docs_dir = _tenant_docs_dir(settings, tenant.id)
    dest = docs_dir / filename
    dest.write_bytes(raw_bytes)

    # Replace any previous DB record with same filename in this tenant
    prev = db.scalar(
        select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant.id,
            DocumentRecord.filename == filename,
        )
    )
    if prev is not None:
        db.delete(prev)
        db.flush()

    record = DocumentRecord(
        tenant_id=tenant.id,
        filename=filename,
        file_size=len(raw_bytes),
        status="queued",
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    background_tasks.add_task(_process_ingestion_job, record.id, str(dest), tenant.id)
    return _serialize_doc(record)


@app.get("/api/documents/jobs/{job_id}", response_model=DocumentOut)
def get_ingestion_job(
    job_id: str,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    record = db.scalar(
        select(DocumentRecord).where(
            DocumentRecord.job_id == job_id,
            DocumentRecord.tenant_id == user.tenant_id,
        )
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ingestion job not found.")
    return _serialize_doc(record)


@app.post("/api/documents/seed-samples", response_model=list[DocumentOut])
def seed_samples(
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    existing_names = {
        r.filename
        for r in db.scalars(
            select(DocumentRecord).where(DocumentRecord.tenant_id == user.tenant_id)
        ).all()
    }
    if not existing_names:
        try:
            recs = _seed_tenant_samples(db, user.tenant_id, get_settings())
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to seed sample documents: {type(exc).__name__}: {exc}",
            ) from exc
        return [_serialize_doc(r) for r in recs]
    all_recs = db.scalars(
        select(DocumentRecord).where(DocumentRecord.tenant_id == user.tenant_id)
    ).all()
    return [_serialize_doc(r) for r in all_recs]


@app.delete("/api/documents/{doc_id}")
def delete_document(
    doc_id: str,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    record = db.get(DocumentRecord, doc_id)
    if record is None or record.tenant_id != user.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    settings = get_settings()
    file_path = _tenant_docs_dir(settings, user.tenant_id) / record.filename
    if file_path.exists():
        file_path.unlink()

    agent = get_agent()
    agent.retriever.delete_source(record.filename, tenant_id=user.tenant_id)
    db.delete(record)
    db.commit()
    return {"status": "deleted", "doc_id": doc_id}


# ---------------- RAGAS Evaluation & Telemetry ----------------


@app.get("/api/evaluation/report")
def get_evaluation_report(
    _user: User = Depends(get_workspace_user),
) -> dict[str, Any]:
    report_path = PROJECT_ROOT / "reports" / "ragas_comparison.json"
    if not report_path.exists():
        return {"generated_at": None, "stages": []}
    return json.loads(report_path.read_text(encoding="utf-8"))


@app.get("/api/evaluation/benchmark-60q")
def get_benchmark_60q_report(
    _user: User = Depends(get_workspace_user),
) -> dict[str, Any]:
    report_path = PROJECT_ROOT / "reports" / "benchmark_60q.json"
    if not report_path.exists():
        return {"generated_at": None, "dataset_total": 0, "stages": []}
    return json.loads(report_path.read_text(encoding="utf-8"))


@app.post("/api/evaluation/run")
def run_evaluation(
    payload: EvaluationRunRequest,
    _user: User = Depends(get_workspace_user),
) -> dict[str, Any]:
    from src.evaluation.ragas_eval import run_three_stage_evaluation

    settings = get_settings()
    agent = get_agent()
    _, json_path, _ = run_three_stage_evaluation(
        settings=settings,
        retriever=agent.retriever,
        retrieval_only=payload.retrieval_only,
    )
    return json.loads(json_path.read_text(encoding="utf-8"))


@app.get("/api/analytics/telemetry", response_model=TelemetryResponse)
def get_telemetry(
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> TelemetryResponse:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None

    events = db.scalars(
        select(UsageEvent)
        .where(UsageEvent.tenant_id == tenant.id)
        .order_by(UsageEvent.id.desc())
        .limit(200)
    ).all()

    latencies = sorted(e.latency_seconds for e in events if e.latency_seconds >= 0)
    total = len(events)
    successes = sum(e.success for e in events)
    tool_counts: dict[str, int] = {}
    for ev in events:
        for tool in json.loads(ev.tools_used_json or "[]"):
            tool_counts[tool] = tool_counts.get(tool, 0) + 1

    def _pct(vals: list[float], p: float) -> float:
        if not vals:
            return 0.0
        idx = (len(vals) - 1) * p
        lo = int(idx)
        hi = min(lo + 1, len(vals) - 1)
        frac = idx - lo
        return round(vals[lo] * (1.0 - frac) + vals[hi] * frac, 3)

    ls_stats = fetch_langsmith_stats(get_settings())
    ls_dict = (
        {
            "source": ls_stats.source,
            "total_runs": ls_stats.total_runs,
            "p50_seconds": ls_stats.p50_seconds,
            "p95_seconds": ls_stats.p95_seconds,
            "mean_seconds": ls_stats.mean_seconds,
            "success_rate": ls_stats.success_rate,
        }
        if ls_stats
        else None
    )

    return TelemetryResponse(
        total_runs=total,
        p50_seconds=_pct(latencies, 0.50),
        p95_seconds=_pct(latencies, 0.95),
        mean_seconds=round(statistics.mean(latencies), 3) if latencies else 0.0,
        success_rate=round(successes / total, 3) if total else 1.0,
        tool_counts=dict(sorted(tool_counts.items(), key=lambda x: x[1], reverse=True)),
        recent_runs=[
            {
                "timestamp": e.created_at.isoformat() if e.created_at else "",
                "thread_id": e.thread_id,
                "retrieval_mode": e.retrieval_mode,
                "model_name": e.model_name,
                "latency_seconds": round(e.latency_seconds, 3),
                "tools_used": json.loads(e.tools_used_json or "[]"),
                "success": bool(e.success),
            }
            for e in events[:25]
        ],
        langsmith=ls_dict,
        quota={
            "plan": tenant.plan,
            "queries_used": tenant.queries_used,
            "monthly_query_limit": tenant.monthly_query_limit,
            "monthly_doc_limit": tenant.monthly_doc_limit,
        },
    )


# ---------------- Billing & Plans ----------------


@app.get("/api/billing/plans")
def list_plans(_user: User = Depends(get_workspace_user)) -> dict[str, Any]:
    return {
        "plans": [
            {
                "id": "free",
                "name": "Starter (Free)",
                "price_usd": PLAN_LIMITS["free"]["price_usd"],
                "monthly_query_limit": PLAN_LIMITS["free"]["monthly_query_limit"],
                "monthly_doc_limit": PLAN_LIMITS["free"]["monthly_doc_limit"],
                "features": [
                    "Hybrid ChromaDB + BM25 + Cross-Encoder",
                    "All 5 Autonomous Agent Tools",
                    "SQLite Persistent Threads",
                ],
            },
            {
                "id": "pro",
                "name": "Pro Workbench",
                "price_usd": PLAN_LIMITS["pro"]["price_usd"],
                "monthly_query_limit": PLAN_LIMITS["pro"]["monthly_query_limit"],
                "monthly_doc_limit": PLAN_LIMITS["pro"]["monthly_doc_limit"],
                "features": [
                    "5,000 Agent Queries / month",
                    "250 Table-Parsed Documents",
                    "CRAG Query Rewriting + LangSmith Traces",
                ],
            },
            {
                "id": "enterprise",
                "name": "Enterprise Team",
                "price_usd": PLAN_LIMITS["enterprise"]["price_usd"],
                "monthly_query_limit": PLAN_LIMITS["enterprise"]["monthly_query_limit"],
                "monthly_doc_limit": PLAN_LIMITS["enterprise"]["monthly_doc_limit"],
                "features": [
                    "100,000 Agent Queries / month",
                    "5,000 Isolated Tenant Documents",
                    "Dedicated Postgres + Redis Ready",
                ],
            },
        ]
    }


@app.post("/api/billing/upgrade")
def upgrade_plan(
    payload: BillingUpgradeRequest,
    user: User = Depends(get_workspace_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tenant = db.get(Tenant, user.tenant_id)
    assert tenant is not None
    limits = PLAN_LIMITS[payload.plan]
    tenant.plan = payload.plan
    tenant.monthly_query_limit = limits["monthly_query_limit"]
    tenant.monthly_doc_limit = limits["monthly_doc_limit"]

    invoice = BillingEvent(
        tenant_id=tenant.id,
        plan=payload.plan,
        amount_usd=limits["price_usd"],
        status="active",
        provider="local_checkout",
    )
    db.add(invoice)
    db.commit()
    db.refresh(tenant)
    db.refresh(invoice)

    return {
        "invoice_id": invoice.id,
        "plan": tenant.plan,
        "amount_usd": invoice.amount_usd,
        "monthly_query_limit": tenant.monthly_query_limit,
        "monthly_doc_limit": tenant.monthly_doc_limit,
    }
