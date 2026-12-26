"""Version 1 background job API endpoints."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.api.deps import get_db_session, get_job_queue
from difflore.api.schemas import IndexingProgressEventResponse, JobCreateRequest, JobResponse
from difflore.core.errors import ServiceUnavailableError
from difflore.db.models import IndexingProgressEvent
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


@router.get("/{job_id}/events")
def get_job_events(
    job_id: uuid.UUID,
    stream: bool = Query(default=False),
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
) -> Any:
    """Return persisted indexing progress events as JSON or Server-Sent Events."""
    job_queue.get_job(db, job_id)
    events = list(
        db.scalars(
            select(IndexingProgressEvent)
            .where(IndexingProgressEvent.job_id == job_id)
            .order_by(IndexingProgressEvent.created_at.asc())
        ).all()
    )
    serialized = [IndexingProgressEventResponse.model_validate(ev) for ev in events]
    if not stream:
        return serialized

    def _event_stream() -> Any:
        for ev in serialized:
            payload = ev.model_dump(mode="json")
            yield f"event: {ev.stage}\ndata: {json.dumps(payload)}\n\n"

    return StreamingResponse(_event_stream(), media_type="text/event-stream")
