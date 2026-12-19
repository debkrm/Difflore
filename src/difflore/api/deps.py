"""FastAPI dependency providers."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends
from redis import Redis
from sqlalchemy.orm import Session

from difflore.core.config import Settings, get_settings
from difflore.core.redis_client import get_redis_client
from difflore.db.session import get_db
from difflore.storage.base import ArtifactStorage
from difflore.storage.local import LocalArtifactStorage
from difflore.worker.queue import JobQueueService


def get_app_settings() -> Settings:
    """Provide application settings."""
    return get_settings()


def get_db_session(db: Session = Depends(get_db)) -> Iterator[Session]:
    """Yield a SQLAlchemy database session."""
    yield db


def get_redis(settings: Settings = Depends(get_app_settings)) -> Iterator[Redis]:
    """Yield a Redis client closed after request completion."""
    client = get_redis_client(settings.redis_url, decode_responses=False)
    try:
        yield client
    finally:
        client.close()


def get_artifact_storage(settings: Settings = Depends(get_app_settings)) -> ArtifactStorage:
    """Provide configured artifact storage adapter."""
    return LocalArtifactStorage(settings.artifact_storage_path)


def get_job_queue(
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> JobQueueService:
    """Provide RQ-backed job coordination service."""
    return JobQueueService(redis_client=redis_client, queue_name=settings.rq_queue_name)
