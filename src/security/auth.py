"""JWT authentication and bcrypt password hashing for multi-tenant workspaces."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.config import get_settings
from src.db.models import Tenant, User, get_db

_bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user: User, expires_minutes: int | None = None) -> str:
    """Issue a signed HS256 JWT containing user_id, tenant_id, email, and role."""
    settings = get_settings()
    exp_mins = expires_minutes or settings.jwt_expire_minutes
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": user.id,
        "tenant_id": user.tenant_id,
        "email": user.email,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=exp_mins)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed HS256 JWT token."""
    settings = get_settings()
    try:
        return jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency resolving the authenticated User from Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
        )
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user no longer exists.",
        )
    return user


_WORKSPACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,56}$")


def ensure_default_workspace_user(db: Session) -> User:
    """Return or create the frictionless default local workspace tenant and user."""
    return _ensure_workspace_identity(
        db=db,
        tenant_id="default",
        user_id="local_workspace_user",
        workspace_name="Aetheris Workspace",
        slug="aetheris-local",
        email="workspace@local",
    )


def ensure_browser_workspace_user(db: Session, workspace_id: str) -> User:
    """Return or create an isolated tenant/user bound to a per-browser X-Workspace-ID."""
    normalized = workspace_id.strip()
    if not _WORKSPACE_ID_RE.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-Workspace-ID header format.",
        )
    tenant_id = f"ws_{normalized}"
    user_id = f"u_{normalized}"
    return _ensure_workspace_identity(
        db=db,
        tenant_id=tenant_id,
        user_id=user_id,
        workspace_name=f"Workspace {normalized[:8]}",
        slug=f"ws-{normalized.lower()}",
        email=f"{normalized.lower()}@workspace.local",
    )


def _ensure_workspace_identity(
    db: Session,
    tenant_id: str,
    user_id: str,
    workspace_name: str,
    slug: str,
    email: str,
) -> User:
    """Idempotently provision a Tenant + User pair, handling concurrent first-load races."""
    existing_user = db.get(User, user_id)
    if existing_user is not None:
        return existing_user

    try:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None:
            tenant = Tenant(
                id=tenant_id,
                name=workspace_name,
                slug=slug,
                plan="enterprise",
                monthly_query_limit=1000000,
                monthly_doc_limit=10000,
                queries_used=0,
            )
            db.add(tenant)
            db.flush()

        user = db.get(User, user_id)
        if user is None:
            user = User(
                id=user_id,
                email=email,
                full_name="Workspace",
                password_hash="local-no-auth",
                role="owner",
                tenant_id=tenant.id,
            )
            db.add(user)
        db.commit()
    except IntegrityError:
        # Parallel initial requests (e.g. threads + documents on first visit) can race on creation.
        db.rollback()

    resolved = db.get(User, user_id)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to provision workspace.",
        )
    return resolved


def get_workspace_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-ID"),
    db: Session = Depends(get_db),
) -> User:
    """Resolve JWT user, per-browser X-Workspace-ID private workspace, or default workspace."""
    if credentials is not None and credentials.credentials:
        payload = decode_access_token(credentials.credentials)
        user = db.get(User, payload.get("sub"))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user no longer exists.",
            )
        return user
    if x_workspace_id is not None and x_workspace_id.strip():
        return ensure_browser_workspace_user(db, x_workspace_id)
    return ensure_default_workspace_user(db)
