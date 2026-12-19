"""Health and readiness endpoints."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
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
