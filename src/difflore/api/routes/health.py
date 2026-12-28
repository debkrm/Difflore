"""Health and readiness endpoints."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, PlainTextResponse
from redis import Redis
from sqlalchemy.orm import Session

from difflore.api.deps import (
    get_app_settings,
    get_artifact_storage,
    get_db_session,
    get_redis,
)
from difflore.api.schemas import DependencyCheck, HealthResponse, ReadinessResponse
from difflore.core.config import Settings
from difflore.core.observability import metrics_registry
from difflore.core.redis_client import check_redis_health
from difflore.db.session import check_database_health
from difflore.storage.base import ArtifactStorage

router = APIRouter(tags=["health"])


def check_qdrant_health(qdrant_url: str, timeout_seconds: float) -> bool:
    """Probe Qdrant HTTP health endpoint."""
    response = httpx.get(f"{qdrant_url.rstrip('/')}/healthz", timeout=timeout_seconds)
    return response.status_code == 200


@router.get("/health", response_model=HealthResponse)
def health_check(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    """Liveness probe confirming the API process is responsive."""
    return HealthResponse(
        status="ok",
        service="difflore-api",
        version=settings.difflore_version,
        environment=settings.difflore_env,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
)
def readiness_check(
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db_session),
    redis_client: Redis = Depends(get_redis),
    storage: ArtifactStorage = Depends(get_artifact_storage),
) -> JSONResponse:
    """Readiness probe verifying PostgreSQL, Redis, Qdrant, and artifact storage."""
    checks: dict[str, DependencyCheck] = {}

    try:
        db_ok = check_database_health(db.get_bind())
        checks["database"] = DependencyCheck(status="ok" if db_ok else "unavailable")
    except Exception:
        checks["database"] = DependencyCheck(
            status="unavailable",
            detail="PostgreSQL connection check failed",
        )

    try:
        redis_ok = check_redis_health(redis_client)
        checks["redis"] = DependencyCheck(status="ok" if redis_ok else "unavailable")
    except Exception:
        checks["redis"] = DependencyCheck(
            status="unavailable",
            detail="Redis PING check failed",
        )

    try:
        qdrant_ok = check_qdrant_health(
            settings.qdrant_url,
            settings.difflore_readiness_timeout_seconds,
        )
        checks["qdrant"] = DependencyCheck(
            status="ok" if qdrant_ok else "unavailable",
            detail=None if qdrant_ok else "Qdrant returned non-200 status",
        )
    except Exception:
        checks["qdrant"] = DependencyCheck(
            status="unavailable",
            detail="Qdrant health check failed",
        )

    try:
        storage_ok = storage.health_check()
        checks["artifact_storage"] = DependencyCheck(status="ok" if storage_ok else "unavailable")
    except Exception:
        checks["artifact_storage"] = DependencyCheck(
            status="unavailable",
            detail="Artifact storage write check failed",
        )

    all_ok = all(item.status == "ok" for item in checks.values())
    payload = ReadinessResponse(
        status="ready" if all_ok else "degraded",
        dependencies=checks,
    )
    return JSONResponse(status_code=200 if all_ok else 503, content=payload.model_dump())


@router.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics(redis_client: Redis = Depends(get_redis)) -> PlainTextResponse:
    """Expose API and shared worker Prometheus metrics in text exposition format."""
    return PlainTextResponse(
        content=metrics_registry.render_prometheus(redis_client=redis_client),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get("/health/alerts")
def health_alerts(
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db_session),
    redis_client: Redis = Depends(get_redis),
    storage: ArtifactStorage = Depends(get_artifact_storage),
) -> JSONResponse:
    """Alertable health check summarizing dependency outages and DLQ backlog."""
    alerts: list[dict[str, str]] = []
    severity = "ok"

    def _add_alert(code: str, level: str, message: str) -> None:
        nonlocal severity
        alerts.append({"code": code, "severity": level, "message": message})
        if level == "critical":
            severity = "critical"
        elif level == "warning" and severity == "ok":
            severity = "warning"

    try:
        if not check_database_health(db.get_bind()):
            _add_alert("database_down", "critical", "PostgreSQL health check returned false")
    except Exception:
        _add_alert("database_unreachable", "critical", "PostgreSQL connection failed")

    dlq_depth = 0
    try:
        if not check_redis_health(redis_client):
            _add_alert("redis_down", "critical", "Redis PING failed")
        else:
            dlq_key = f"difflore:dlq:{settings.rq_queue_name}"
            dlq_depth = int(redis_client.llen(dlq_key) or 0)
            if dlq_depth >= settings.worker_dlq_alert_threshold:
                _add_alert(
                    "dlq_backlog",
                    "warning",
                    f"Dead-letter queue depth ({dlq_depth}) reached threshold "
                    f"({settings.worker_dlq_alert_threshold})",
                )
    except Exception:
        _add_alert("redis_unreachable", "critical", "Redis connection failed")

    try:
        if not check_qdrant_health(
            settings.qdrant_url,
            settings.difflore_readiness_timeout_seconds,
        ):
            _add_alert("qdrant_down", "critical", "Qdrant health check returned non-200")
    except Exception:
        _add_alert("qdrant_unreachable", "critical", "Qdrant health check failed")

    try:
        if not storage.health_check():
            _add_alert("artifact_storage_down", "critical", "Artifact storage check failed")
    except Exception:
        _add_alert("artifact_storage_error", "critical", "Artifact storage write check failed")

    status_code = 503 if severity == "critical" else 200
    return JSONResponse(
        status_code=status_code,
        content={
            "status": severity,
            "dlq_depth": dlq_depth,
            "alerts": alerts,
        },
    )
