"""HTTP middleware for request ID correlation, access logging, and rate limiting."""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import Depends, Request
from redis import Redis
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from difflore.api.deps import get_app_settings, get_db_session, get_redis
from difflore.core.auth import extract_bearer_token, get_user_workspace_ids, verify_access_token
from difflore.core.config import Settings
from difflore.core.errors import RateLimitError
from difflore.core.logging import request_id_var
from difflore.core.observability import metrics_registry, start_span
from difflore.core.redis_client import RateLimiter

logger = logging.getLogger(__name__)


def _sanitize_request_id(raw_value: str | None) -> str:
    if raw_value:
        cleaned = raw_value.strip()
        if cleaned and len(cleaned) <= 64 and all(c.isalnum() or c in "-_" for c in cleaned):
            return cleaned
    return uuid.uuid4().hex


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attaches request/trace IDs, logs completion, and records HTTP Prometheus metrics."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        req_id = _sanitize_request_id(request.headers.get("X-Request-ID"))
        trace_id = _sanitize_request_id(request.headers.get("X-Trace-ID"))
        request.state.request_id = req_id
        request.state.trace_id = trace_id
        token = request_id_var.set(req_id)
        start = time.perf_counter()

        with start_span("http.request", trace_id=trace_id) as (active_trace, span_id):
            try:
                response = await call_next(request)
            finally:
                duration_ms = int((time.perf_counter() - start) * 1000)
                request_id_var.reset(token)

        response.headers["X-Request-ID"] = req_id
        response.headers["X-Trace-ID"] = active_trace
        metrics_registry.inc_counter(
            "difflore_http_requests_total",
            labels={
                "method": request.method,
                "path": request.url.path,
                "status": str(response.status_code),
            },
            help_text="Total HTTP requests served",
        )
        metrics_registry.observe(
            "difflore_http_request_duration_ms",
            float(duration_ms),
            labels={"method": request.method, "path": request.url.path},
            help_text="HTTP request latency in milliseconds",
        )
        logger.info(
            "HTTP request completed",
            extra={
                "request_id": req_id,
                "trace_id": active_trace,
                "span_id": span_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response


def _check_limit(
    redis_client: Redis,
    *,
    subject_key: str,
    scope: str,
    limit: int,
    window_seconds: int,
) -> None:
    limiter = RateLimiter(redis_client, limit=limit, window_seconds=window_seconds)
    result = limiter.check(subject_key)
    if not result.allowed:
        metrics_registry.inc_counter(
            "difflore_rate_limit_hits_total",
            labels={"scope": scope},
            help_text="Total rate limit rejections",
        )
        raise RateLimitError(
            f"Too many requests ({scope} rate limit exceeded); retry later",
            details={
                "scope": scope,
                "limit": result.limit,
                "remaining": result.remaining,
                "reset_after_seconds": result.reset_after_seconds,
            },
        )


def enforce_rate_limit(
    request: Request,
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db_session),
) -> None:
    """Apply fixed-window Redis rate limiting per IP, user, and verified workspace."""
    client_host = request.client.host if request.client else "unknown"
    window = settings.rate_limit_window_seconds

    try:
        _check_limit(
            redis_client,
            subject_key=f"api:{client_host}",
            scope="ip",
            limit=settings.rate_limit_requests_per_minute,
            window_seconds=window,
        )

        # Per-user rate limit when authenticated via Bearer token
        user_uuid = None
        try:
            token = extract_bearer_token(request)
            if token:
                principal = verify_access_token(
                    token, secret_key=settings.auth_secret_key.get_secret_value()
                )
                user_uuid = principal.user_id
        except Exception:
            user_uuid = None

        if user_uuid is not None:
            _check_limit(
                redis_client,
                subject_key=f"user:{user_uuid}",
                scope="user",
                limit=settings.rate_limit_user_requests_per_minute,
                window_seconds=window,
            )

        # Per-workspace rate limit only for verified workspace memberships
        raw_ws = (
            request.path_params.get("workspace_id")
            or request.headers.get("X-Workspace-ID")
            or request.query_params.get("workspace_id")
        )
        if raw_ws and user_uuid is not None:
            import uuid as _uuid

            try:
                ws_uuid = _uuid.UUID(str(raw_ws))
                if ws_uuid in get_user_workspace_ids(db, user_uuid):
                    _check_limit(
                        redis_client,
                        subject_key=f"workspace:{ws_uuid}",
                        scope="workspace",
                        limit=settings.rate_limit_workspace_requests_per_minute,
                        window_seconds=window,
                    )
            except ValueError:
                pass
    except RateLimitError:
        raise
    except Exception:
        # Degrade gracefully on rate-limit lookup if Redis is unreachable;
        # endpoints requiring Redis (e.g. job queue) still fail explicitly.
        return
