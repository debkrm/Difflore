"""Unit tests for JobQueueService and background task execution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from rq.exceptions import NoSuchJobError
from sqlalchemy.orm import Session, sessionmaker

from difflore.core.errors import ConflictError, NotFoundError
from difflore.db.models import JobStatus
from difflore.storage.local import LocalArtifactStorage
from difflore.worker import queue as queue_module
from difflore.worker.queue import JobQueueService
from difflore.worker.tasks import execute_job
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


@dataclass
class _StubRQJob:
    id: str
    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True


class _StubQueue:
    def __init__(self, name: str, connection: Any) -> None:
        self.name = name
        self.connection = connection
        self.enqueued: list[tuple[Any, tuple[Any, ...], str]] = []

    def enqueue(self, func: Any, *args: Any, job_id: str, **kwargs: Any) -> _StubRQJob:
        self.enqueued.append((func, args, job_id))
        return _StubRQJob(id=job_id)


def test_job_submit_execute_and_artifact_creation(
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(queue_module, "Queue", _StubQueue)
    fake_redis = FakeRedis()
    service = JobQueueService(redis_client=fake_redis, queue_name="test-queue")

    job = service.submit_job(db_session, job_type="sample", payload={"message": "hello"})
    assert job.status == JobStatus.QUEUED.value
    assert job.rq_job_id == f"difflore-{job.id}"

    storage = LocalArtifactStorage(tmp_path / "artifacts")
    result = execute_job(
        str(job.id),
        session_factory=db_session_factory,
        redis_client=fake_redis,
        storage=storage,
    )
    assert result["echo"] == "hello"

    db_session.expire_all()
    updated = service.get_job(db_session, job.id)
    assert updated.status == JobStatus.SUCCEEDED.value
    assert updated.attempts == 1
    assert updated.artifact_ref == f"jobs/{job.id}/result.json"
    assert storage.exists(updated.artifact_ref) is True


def test_job_failure_and_retry_flow(
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(queue_module, "Queue", _StubQueue)
    fake_redis = FakeRedis()
    service = JobQueueService(redis_client=fake_redis, queue_name="test-queue")
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    job = service.submit_job(
        db_session,
        job_type="sample",
        payload={"simulate_failure": True, "fail_until_attempt": 1, "message": "recovered"},
        max_retries=2,
    )

    with pytest.raises(RuntimeError):
        execute_job(
            str(job.id),
            session_factory=db_session_factory,
            redis_client=fake_redis,
            storage=storage,
        )

    db_session.expire_all()
    failed = service.get_job(db_session, job.id)
    assert failed.status == JobStatus.FAILED.value
    assert failed.attempts == 1
    assert "Simulated failure" in (failed.error_message or "")

    retried = service.retry_job(db_session, job.id)
    assert retried.status == JobStatus.QUEUED.value

    execute_job(
        str(job.id),
        session_factory=db_session_factory,
        redis_client=fake_redis,
        storage=storage,
    )
    db_session.expire_all()
    succeeded = service.get_job(db_session, job.id)
    assert succeeded.status == JobStatus.SUCCEEDED.value
    assert succeeded.attempts == 2
    assert succeeded.result_json["echo"] == "recovered"


def test_job_cancel_and_conflict_guards(
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
) -> None:
    monkeypatch.setattr(queue_module, "Queue", _StubQueue)

    class _StubRQJobFinder:
        @staticmethod
        def fetch(job_id: str, connection: Any) -> _StubRQJob:
            raise NoSuchJobError(job_id)

    monkeypatch.setattr(queue_module, "RQJob", _StubRQJobFinder)

    service = JobQueueService(redis_client=FakeRedis(), queue_name="test-queue")
    job = service.submit_job(db_session, job_type="sample", max_retries=1)

    cancelled = service.cancel_job(db_session, job.id)
    assert cancelled.status == JobStatus.CANCELLED.value

    with pytest.raises(ConflictError):
        service.cancel_job(db_session, job.id)

    retried = service.retry_job(db_session, job.id)
    assert retried.status == JobStatus.QUEUED.value

    with pytest.raises(NotFoundError):
        service.get_job(db_session, uuid.uuid4())


def test_enqueue_failure_marks_job_failed_and_allows_retry(
    monkeypatch: pytest.MonkeyPatch,
    db_session: Session,
) -> None:
    class _FlakyQueue:
        should_fail = True

        def __init__(self, name: str, connection: Any) -> None:
            self.name = name
            self.connection = connection

        def enqueue(self, func: Any, *args: Any, job_id: str, **kwargs: Any) -> _StubRQJob:
            if self.should_fail:
                raise RedisConnectionError("redis down")
            return _StubRQJob(id=job_id)

    monkeypatch.setattr(queue_module, "Queue", _FlakyQueue)
    service = JobQueueService(redis_client=FakeRedis(), queue_name="test-queue")

    with pytest.raises(RedisConnectionError):
        service.submit_job(db_session, job_type="sample", payload={"message": "retry-me"})

    jobs = service.list_jobs(db_session)
    assert len(jobs) == 1
    failed_job = jobs[0]
    assert failed_job.status == JobStatus.FAILED.value
    assert failed_job.rq_job_id is None
    assert "Failed to enqueue job" in (failed_job.error_message or "")

    with pytest.raises(RedisConnectionError):
        service.retry_job(db_session, failed_job.id)

    db_session.refresh(failed_job)
    assert failed_job.status == JobStatus.FAILED.value
    assert "Failed to enqueue job" in (failed_job.error_message or "")

    _FlakyQueue.should_fail = False
    requeued = service.retry_job(db_session, failed_job.id)
    assert requeued.status == JobStatus.QUEUED.value
    assert requeued.rq_job_id is not None
