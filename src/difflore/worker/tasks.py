"""RQ background task definitions."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any

from redis import Redis
from sqlalchemy.orm import Session

from difflore.core.config import get_settings
from difflore.core.errors import NotFoundError
from difflore.core.logging import redact_secrets
from difflore.core.redis_client import DistributedLock, get_redis_client
from difflore.db.base import utc_now
from difflore.db.models import IndexingJob, JobStatus
from difflore.db.session import get_session_factory
from difflore.rag.indexer import RepositoryIndexer
from difflore.storage.base import ArtifactStorage
from difflore.storage.local import LocalArtifactStorage

logger = logging.getLogger(__name__)


def _default_lock_factory(
    redis_client: Redis | None,
    job_id: str,
) -> AbstractContextManager[Any]:
    if redis_client is None:
        return nullcontext()
    return DistributedLock(redis_client, f"job:{job_id}", ttl_seconds=60)


def execute_job(
    job_id: str,
    *,
    session_factory: Callable[[], Session] | None = None,
    redis_client: Redis | None = None,
    storage: ArtifactStorage | None = None,
) -> dict[str, Any]:
    """Execute a persisted IndexingJob by UUID and record result/artifact state."""
    settings = get_settings()
    make_session = session_factory or get_session_factory()
    resolved_storage = storage or LocalArtifactStorage(settings.artifact_storage_path)

    active_redis = redis_client
    owns_redis = False
    if active_redis is None:
        try:
            active_redis = get_redis_client(settings.redis_url, decode_responses=False)
            owns_redis = True
        except Exception:
            active_redis = None

    try:
        lock_ctx = _default_lock_factory(active_redis, job_id)
        with lock_ctx as lock:
            if isinstance(lock, DistributedLock) and not lock.acquired:
                logger.warning(
                    "Skipping job execution; lock already held", extra={"job_id": job_id}
                )
                return {"status": "skipped", "reason": "lock_held"}

            with make_session() as session:
                parsed_id = uuid.UUID(job_id)
                job = session.get(IndexingJob, parsed_id)
                if job is None:
                    raise NotFoundError("Background job not found", details={"job_id": job_id})

                if job.status == JobStatus.CANCELLED.value:
                    logger.info("Job cancelled before execution", extra={"job_id": job_id})
                    return {"status": JobStatus.CANCELLED.value}

                job.status = JobStatus.RUNNING.value
                job.attempts += 1
                job.started_at = utc_now()
                job.error_message = None
                session.commit()

                try:
                    result, artifact_ref = _run_job_handler(job, resolved_storage, session=session)
                    session.refresh(job)
                    if job.status == JobStatus.CANCELLED.value:
                        logger.info("Job cancelled during execution", extra={"job_id": job_id})
                        return {"status": JobStatus.CANCELLED.value}

                    job.status = JobStatus.SUCCEEDED.value
                    job.result_json = result
                    job.artifact_ref = artifact_ref
                    job.completed_at = utc_now()
                    session.commit()
                    logger.info("Job completed", extra={"job_id": job_id, "job_type": job.job_type})
                    return result
                except Exception as exc:
                    job.status = JobStatus.FAILED.value
                    job.error_message = redact_secrets(str(exc))
                    job.completed_at = utc_now()
                    session.commit()
                    logger.exception(
                        "Job failed", extra={"job_id": job_id, "job_type": job.job_type}
                    )
                    raise
    finally:
        if owns_redis and active_redis is not None:
            active_redis.close()


def _run_job_handler(
    job: IndexingJob,
    storage: ArtifactStorage,
    *,
    session: Session | None = None,
) -> tuple[dict[str, Any], str]:
    payload = job.payload_json or {}
    if job.job_type in {"repo_index", "repo_reindex"}:
        if session is None:
            raise RuntimeError("Database session is required for repository indexing jobs")
        if job.repository_id is None:
            raise ValueError("repository_id is required for repository indexing jobs")
        clone_url = str(payload.get("clone_url", "")).strip()
        if not clone_url:
            raise ValueError("payload.clone_url is required for repository indexing jobs")
        mode = "full" if job.job_type == "repo_reindex" else str(payload.get("mode", "incremental"))
        indexer = RepositoryIndexer(session, storage)
        summary, artifact_ref = indexer.index_repository(
            repository_id=job.repository_id,
            clone_url=clone_url,
            branch_name=payload.get("branch"),
            commit_sha=payload.get("commit_sha"),
            mode=mode,
            job=job,
        )
        return summary, artifact_ref or f"jobs/{job.id}/index_report.json"

    if job.job_type != "sample":
        raise ValueError(f"Unsupported job_type: {job.job_type}")

    fail_until = int(payload.get("fail_until_attempt", 1))
    if payload.get("simulate_failure") and job.attempts <= fail_until:
        raise RuntimeError(f"Simulated failure on attempt {job.attempts}")

    result = {
        "job_id": str(job.id),
        "job_type": job.job_type,
        "attempt": job.attempts,
        "echo": payload.get("message", "sample job processed"),
        "processed_at": utc_now().isoformat(),
    }
    artifact_path = f"jobs/{job.id}/result.json"
    artifact_ref = storage.write_bytes(artifact_path, json.dumps(result, indent=2).encode("utf-8"))
    return result, artifact_ref
