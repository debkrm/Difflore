"""Job submission, tracking, retry, and cancellation coordination with RQ."""

from __future__ import annotations

import uuid
from typing import Any

from redis import Redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import Job as RQJob
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.core.config import get_settings
from difflore.core.errors import ConflictError, NotFoundError
from difflore.core.logging import redact_secrets
from difflore.db.base import utc_now
from difflore.db.models import IndexingJob, JobStatus
from difflore.worker.tasks import execute_job


class JobQueueService:
    """Coordinates PostgreSQL job persistence with RQ queue operations."""

    def __init__(self, redis_client: Redis, queue_name: str | None = None) -> None:
        self.redis_client = redis_client
        self.queue_name = queue_name or get_settings().rq_queue_name
        self.queue = Queue(name=self.queue_name, connection=redis_client)

    def _enqueue_or_fail(
        self,
        session: Session,
        job: IndexingJob,
        *,
        rq_job_id: str,
    ) -> IndexingJob:
        try:
            rq_job = self.queue.enqueue(execute_job, str(job.id), job_id=rq_job_id)
        except Exception as exc:
            job.status = JobStatus.FAILED.value
            job.error_message = redact_secrets(f"Failed to enqueue job: {exc}")
            job.completed_at = utc_now()
            session.commit()
            session.refresh(job)
            raise

        job.rq_job_id = rq_job.id
        session.commit()
        session.refresh(job)
        return job

    def submit_job(
        self,
        session: Session,
        *,
        job_type: str = "sample",
        payload: dict[str, Any] | None = None,
        workspace_id: uuid.UUID | None = None,
        repository_id: uuid.UUID | None = None,
        branch_id: uuid.UUID | None = None,
        max_retries: int = 3,
    ) -> IndexingJob:
        job = IndexingJob(
            workspace_id=workspace_id,
            repository_id=repository_id,
            branch_id=branch_id,
            job_type=job_type,
            status=JobStatus.QUEUED.value,
            max_retries=max_retries,
            payload_json=payload or {},
        )
        session.add(job)
        session.commit()
        session.refresh(job)

        return self._enqueue_or_fail(session, job, rq_job_id=f"difflore-{job.id}")

    def get_job(self, session: Session, job_id: uuid.UUID) -> IndexingJob:
        job = session.get(IndexingJob, job_id)
        if job is None:
            raise NotFoundError("Job not found", details={"job_id": str(job_id)})
        return job

    def list_jobs(
        self,
        session: Session,
        *,
        status: str | None = None,
        workspace_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[IndexingJob]:
        stmt = select(IndexingJob).order_by(IndexingJob.created_at.desc())
        if status is not None:
            stmt = stmt.where(IndexingJob.status == status)
        if workspace_id is not None:
            stmt = stmt.where(IndexingJob.workspace_id == workspace_id)
        stmt = stmt.limit(limit).offset(offset)
        return list(session.scalars(stmt).all())

    def retry_job(self, session: Session, job_id: uuid.UUID) -> IndexingJob:
        job = self.get_job(session, job_id)
        if job.status not in {JobStatus.FAILED.value, JobStatus.CANCELLED.value}:
            raise ConflictError(
                "Only failed or cancelled jobs can be retried",
                details={"job_id": str(job.id), "status": job.status},
            )
        if job.attempts >= job.max_retries:
            raise ConflictError(
                "Job has reached maximum retry attempts",
                details={
                    "job_id": str(job.id),
                    "attempts": job.attempts,
                    "max_retries": job.max_retries,
                },
            )

        job.status = JobStatus.QUEUED.value
        job.error_message = None
        job.completed_at = None
        session.commit()

        retry_rq_id = f"difflore-{job.id}-r{job.attempts + 1}-{uuid.uuid4().hex[:8]}"
        return self._enqueue_or_fail(session, job, rq_job_id=retry_rq_id)

    def cancel_job(self, session: Session, job_id: uuid.UUID) -> IndexingJob:
        job = self.get_job(session, job_id)
        if job.status in {
            JobStatus.SUCCEEDED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
        }:
            raise ConflictError(
                "Job cannot be cancelled in its current state",
                details={"job_id": str(job.id), "status": job.status},
            )

        if job.rq_job_id:
            try:
                rq_job = RQJob.fetch(job.rq_job_id, connection=self.redis_client)
                rq_job.cancel()
            except NoSuchJobError:
                pass

        job.status = JobStatus.CANCELLED.value
        job.completed_at = utc_now()
        session.commit()
        session.refresh(job)
        return job

    def list_dlq_jobs(
        self, session: Session, *, limit: int = 50, offset: int = 0
    ) -> list[IndexingJob]:
        """List jobs that have been dead-lettered after exhausting retries."""
        stmt = (
            select(IndexingJob)
            .where(IndexingJob.status == JobStatus.DEAD_LETTERED.value)
            .order_by(IndexingJob.dead_lettered_at.desc(), IndexingJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(session.scalars(stmt).all())

    def replay_dlq_job(self, session: Session, job_id: uuid.UUID) -> IndexingJob:
        """Replay a dead-lettered job by resetting attempts and re-enqueuing it."""
        job = self.get_job(session, job_id)
        if job.status != JobStatus.DEAD_LETTERED.value:
            raise ConflictError(
                "Only dead-lettered jobs can be replayed",
                details={"job_id": str(job.id), "status": job.status},
            )
        job.status = JobStatus.QUEUED.value
        job.attempts = 0
        job.error_message = None
        job.dead_lettered_at = None
        job.next_retry_at = None
        job.completed_at = None
        session.commit()

        replay_rq_id = f"difflore-{job.id}-replay-{uuid.uuid4().hex[:8]}"
        return self._enqueue_or_fail(session, job, rq_job_id=replay_rq_id)
