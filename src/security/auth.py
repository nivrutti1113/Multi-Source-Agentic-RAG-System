"""JWT authentication and bcrypt password hashing for multi-tenant workspaces."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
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


def ensure_default_workspace_user(db: Session) -> User:
    """Return or create the frictionless default local workspace tenant and user."""
    tenant = db.get(Tenant, "default")
    if tenant is None:
        tenant = Tenant(
            id="default",
            name="Aetheris Workspace",
            slug="aetheris-local",
            plan="enterprise",
            monthly_query_limit=1000000,
            monthly_doc_limit=10000,
            queries_used=0,
        )
        db.add(tenant)
        db.flush()

    user = db.get(User, "local_workspace_user")
    if user is None:
        user = User(
            id="local_workspace_user",
            email="workspace@local",
            full_name="Workspace",
            password_hash="local-no-auth",
            role="owner",
            tenant_id=tenant.id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def get_workspace_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve authenticated JWT user if Bearer token is provided; otherwise use default local workspace."""
    if credentials is not None and credentials.credentials:
        payload = decode_access_token(credentials.credentials)
        user = db.get(User, payload.get("sub"))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user no longer exists.",
            )
        return user
    return ensure_default_workspace_user(db)
