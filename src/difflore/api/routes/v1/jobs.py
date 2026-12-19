"""Version 1 background job API endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from difflore.api.deps import get_db_session, get_job_queue
from difflore.api.schemas import JobCreateRequest, JobResponse
from difflore.core.errors import ServiceUnavailableError
from difflore.worker.queue import JobQueueService

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def submit_job(
    request: JobCreateRequest,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> JobResponse:
    """Persist and enqueue a background job onto RQ."""
    try:
        job = job_queue.submit_job(
            db,
            job_type=request.job_type,
            payload=request.payload,
            workspace_id=request.workspace_id,
            repository_id=request.repository_id,
            branch_id=request.branch_id,
            max_retries=request.max_retries,
        )
    except RedisError as exc:
        raise ServiceUnavailableError("Redis job queue is unavailable") from exc
    return JobResponse.model_validate(job)


@router.get("", response_model=list[JobResponse])
def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> list[JobResponse]:
    """List background jobs ordered by newest first."""
    jobs = job_queue.list_jobs(
        db,
        status=status_filter,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )
    return [JobResponse.model_validate(job) for job in jobs]


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> JobResponse:
    """Retrieve current status and result of a background job."""
    job = job_queue.get_job(db, job_id)
    return JobResponse.model_validate(job)


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> JobResponse:
    """Re-enqueue a failed or cancelled job."""
    try:
        job = job_queue.retry_job(db, job_id)
    except RedisError as exc:
        raise ServiceUnavailableError("Redis job queue is unavailable") from exc
    return JobResponse.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> JobResponse:
    """Cancel a queued or running background job."""
    try:
        job = job_queue.cancel_job(db, job_id)
    except RedisError as exc:
        raise ServiceUnavailableError("Redis job queue is unavailable") from exc
    return JobResponse.model_validate(job)
