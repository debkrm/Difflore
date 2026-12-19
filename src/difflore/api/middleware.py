"""HTTP middleware for request ID correlation, access logging, and rate limiting."""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import Depends, Request
from redis import Redis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from difflore.api.deps import get_app_settings, get_redis
from difflore.core.config import Settings
from difflore.core.errors import RateLimitError
from difflore.core.logging import request_id_var
from difflore.core.redis_client import RateLimiter

logger = logging.getLogger(__name__)


def _sanitize_request_id(raw_value: str | None) -> str:
    if raw_value:
        cleaned = raw_value.strip()
        if cleaned and len(cleaned) <= 64 and all(c.isalnum() or c in "-_" for c in cleaned):
            return cleaned
    return uuid.uuid4().hex


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attaches a request ID to each HTTP request, logs completion, and echoes X-Request-ID."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        req_id = _sanitize_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = req_id
        token = request_id_var.set(req_id)
        start = time.perf_counter()

        try:
            response = await call_next(request)
        finally:
            duration_ms = int((time.perf_counter() - start) * 1000)
            request_id_var.reset(token)

        response.headers["X-Request-ID"] = req_id
        logger.info(
            "HTTP request completed",
            extra={
                "request_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response


def enforce_rate_limit(
    request: Request,
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Apply fixed-window Redis rate limiting per client host on API routes."""
    client_host = request.client.host if request.client else "unknown"
    limiter = RateLimiter(
        redis_client,
        limit=settings.rate_limit_requests_per_minute,
        window_seconds=settings.rate_limit_window_seconds,
    )
    try:
        result = limiter.check(f"api:{client_host}")
    except Exception:
        # Degrade gracefully on rate-limit lookup if Redis is unreachable;
        # endpoints requiring Redis (e.g. job queue) still fail explicitly.
        return

    if not result.allowed:
        raise RateLimitError(
            "Too many requests; retry later",
            details={
                "limit": result.limit,
                "remaining": result.remaining,
                "reset_after_seconds": result.reset_after_seconds,
            },
        )
