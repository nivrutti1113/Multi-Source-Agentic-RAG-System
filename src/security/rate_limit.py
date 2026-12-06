"""Per-tenant sliding-window rate limiting and SaaS plan quota enforcement."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, status

from src.db.models import Tenant

PLAN_LIMITS: dict[str, dict[str, int]] = {
    "free": {"monthly_query_limit": 100, "monthly_doc_limit": 15, "price_usd": 0},
    "pro": {"monthly_query_limit": 5000, "monthly_doc_limit": 250, "price_usd": 29},
    "enterprise": {"monthly_query_limit": 100000, "monthly_doc_limit": 5000, "price_usd": 149},
}

_WINDOW_LOCK = Lock()
_TENANT_REQUEST_TIMESTAMPS: dict[str, deque[float]] = defaultdict(deque)


def enforce_rate_limit(tenant_id: str, max_rpm: int = 30) -> None:
    """Enforce sliding 60-second per-tenant RPM rate limit."""
    now = time.time()
    cutoff = now - 60.0
    with _WINDOW_LOCK:
        bucket = _TENANT_REQUEST_TIMESTAMPS[tenant_id]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_rpm:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded ({max_rpm} requests/minute). Please retry shortly.",
            )
        bucket.append(now)


def enforce_tenant_quota(tenant: Tenant) -> None:
    """Ensure the tenant has remaining monthly query quota."""
    if tenant.queries_used >= tenant.monthly_query_limit:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Monthly query quota reached ({tenant.queries_used}/{tenant.monthly_query_limit}) "
                f"on the '{tenant.plan}' plan. Upgrade your plan in Billing to continue."
            ),
        )
