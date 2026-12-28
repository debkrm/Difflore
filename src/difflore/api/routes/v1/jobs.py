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
from difflore.core.auth import (
    Principal,
    get_optional_principal,
    get_user_workspace_ids,
    require_workspace_role,
)
from difflore.core.errors import AuthorizationError, NotFoundError, ServiceUnavailableError
from difflore.db.models import Branch, IndexingJob, IndexingProgressEvent, JobStatus, Repository
from difflore.worker.queue import JobQueueService

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _authorize_job_access(
    db: Session,
    job: IndexingJob,
    principal: Principal | None,
    *,
    min_role: str = "viewer",
) -> None:
    if principal is None:
        return
    if job.workspace_id is None:
        raise AuthorizationError("Job is not scoped to an accessible workspace")
    require_workspace_role(db, job.workspace_id, principal, min_role=min_role)


@router.post("", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def submit_job(
    request: JobCreateRequest,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Persist and enqueue a background job onto RQ."""
    if request.workspace_id is not None:
        require_workspace_role(db, request.workspace_id, principal, min_role="member")
    elif principal is not None:
        raise AuthorizationError("workspace_id is required for authenticated job submission")

    if request.repository_id is not None:
        repo = db.get(Repository, request.repository_id)
        if repo is None:
            raise NotFoundError(
                "Repository not found",
                details={"repository_id": str(request.repository_id)},
            )
        if request.workspace_id is not None and repo.workspace_id != request.workspace_id:
            raise AuthorizationError(
                "Repository does not belong to the specified workspace",
                details={
                    "workspace_id": str(request.workspace_id),
                    "repository_id": str(request.repository_id),
                },
            )
        if principal is not None:
            require_workspace_role(db, repo.workspace_id, principal, min_role="member")

    if request.branch_id is not None:
        branch = db.get(Branch, request.branch_id)
        if branch is None:
            raise NotFoundError("Branch not found", details={"branch_id": str(request.branch_id)})
        if request.repository_id is not None and branch.repository_id != request.repository_id:
            raise AuthorizationError(
                "Branch does not belong to the specified repository",
                details={
                    "repository_id": str(request.repository_id),
                    "branch_id": str(request.branch_id),
                },
            )
        if principal is not None:
            branch_repo = db.get(Repository, branch.repository_id)
            if branch_repo is not None:
                require_workspace_role(db, branch_repo.workspace_id, principal, min_role="member")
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
    principal: Principal | None = Depends(get_optional_principal),
) -> list[JobResponse]:
    """List background jobs ordered by newest first."""
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="viewer")
        jobs = job_queue.list_jobs(
            db, status=status_filter, workspace_id=workspace_id, limit=limit, offset=offset
        )
        return [JobResponse.model_validate(job) for job in jobs]

    if principal is not None:
        ws_ids = get_user_workspace_ids(db, principal.user_id)
        if not ws_ids:
            return []
        stmt = (
            select(IndexingJob)
            .where(IndexingJob.workspace_id.in_(ws_ids))
            .order_by(IndexingJob.created_at.desc())
        )
        if status_filter is not None:
            stmt = stmt.where(IndexingJob.status == status_filter)
        jobs = list(db.scalars(stmt.limit(limit).offset(offset)).all())
        return [JobResponse.model_validate(job) for job in jobs]

    jobs = job_queue.list_jobs(
        db, status=status_filter, workspace_id=None, limit=limit, offset=offset
    )
    return [JobResponse.model_validate(job) for job in jobs]


@router.get("/dlq", response_model=list[JobResponse])
def list_dlq_jobs(
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[JobResponse]:
    """List dead-lettered jobs awaiting manual inspection or replay."""
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="viewer")
        stmt = (
            select(IndexingJob)
            .where(
                IndexingJob.status == JobStatus.DEAD_LETTERED.value,
                IndexingJob.workspace_id == workspace_id,
            )
            .order_by(IndexingJob.dead_lettered_at.desc(), IndexingJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return [JobResponse.model_validate(job) for job in db.scalars(stmt).all()]

    if principal is not None:
        ws_ids = get_user_workspace_ids(db, principal.user_id)
        if not ws_ids:
            return []
        stmt = (
            select(IndexingJob)
            .where(
                IndexingJob.status == JobStatus.DEAD_LETTERED.value,
                IndexingJob.workspace_id.in_(ws_ids),
            )
            .order_by(IndexingJob.dead_lettered_at.desc(), IndexingJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return [JobResponse.model_validate(job) for job in db.scalars(stmt).all()]

    jobs = job_queue.list_dlq_jobs(db, limit=limit, offset=offset)
    return [JobResponse.model_validate(job) for job in jobs]


@router.post("/{job_id}/replay", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def replay_dlq_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Replay a dead-lettered job back onto the active queue."""
    existing = job_queue.get_job(db, job_id)
    _authorize_job_access(db, existing, principal, min_role="member")
    try:
        job = job_queue.replay_dlq_job(db, job_id)
    except RedisError as exc:
        raise ServiceUnavailableError("Redis job queue is unavailable") from exc
    return JobResponse.model_validate(job)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Retrieve current status and result of a background job."""
    job = job_queue.get_job(db, job_id)
    _authorize_job_access(db, job, principal, min_role="viewer")
    return JobResponse.model_validate(job)


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_job(
    job_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Re-enqueue a failed or cancelled job."""
    existing = job_queue.get_job(db, job_id)
    _authorize_job_access(db, existing, principal, min_role="member")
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
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Cancel a queued or running background job."""
    existing = job_queue.get_job(db, job_id)
    _authorize_job_access(db, existing, principal, min_role="member")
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
    principal: Principal | None = Depends(get_optional_principal),
) -> Any:
    """Return persisted indexing progress events as JSON or Server-Sent Events."""
    job = job_queue.get_job(db, job_id)
    _authorize_job_access(db, job, principal, min_role="viewer")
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
