"""End-to-end tests verifying job submission, worker processing, retry, and cancel."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rq.exceptions import NoSuchJobError
from sqlalchemy.orm import Session, sessionmaker

from difflore.api.deps import get_artifact_storage, get_db_session, get_job_queue, get_redis
from difflore.api.main import create_app
from difflore.core.config import Settings
from difflore.storage.local import LocalArtifactStorage
from difflore.worker import queue as queue_module
from difflore.worker.queue import JobQueueService
from difflore.worker.tasks import execute_job
from tests.conftest import FakeRedis

pytestmark = pytest.mark.e2e


@dataclass
class _InMemoryRQJob:
    id: str
    func: Any
    args: tuple[Any, ...]
    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True


class _InMemoryQueue:
    """In-memory RQ queue stand-in that captures enqueued jobs for worker replay."""

    pending: list[_InMemoryRQJob] = []

    def __init__(self, name: str, connection: Any) -> None:
        self.name = name
        self.connection = connection

    def enqueue(self, func: Any, *args: Any, job_id: str, **kwargs: Any) -> _InMemoryRQJob:
        item = _InMemoryRQJob(id=job_id, func=func, args=args)
        self.pending.append(item)
        return item


def test_end_to_end_job_submit_process_retry_and_cancel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    _InMemoryQueue.pending = []
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)

    class _LookupRQJob:
        @staticmethod
        def fetch(job_id: str, connection: Any) -> _InMemoryRQJob:
            for item in _InMemoryQueue.pending:
                if item.id == job_id:
                    return item
            raise NoSuchJobError(job_id)

    monkeypatch.setattr(queue_module, "RQJob", _LookupRQJob)

    fake_redis = FakeRedis()
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    app = create_app(tmp_settings)

    def _override_db() -> Iterator[Session]:
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_artifact_storage] = lambda: storage
    app.dependency_overrides[get_job_queue] = lambda: JobQueueService(
        redis_client=fake_redis,
        queue_name=tmp_settings.rq_queue_name,
    )

    client = TestClient(app)

    # 1. Submit a sample job via API
    submit_resp = client.post(
        "/api/v1/jobs",
        json={"job_type": "sample", "payload": {"message": "e2e-check"}},
    )
    assert submit_resp.status_code == 202
    job_id = submit_resp.json()["id"]
    assert submit_resp.json()["status"] == "queued"

    # 2. Process queued job via worker task
    assert len(_InMemoryQueue.pending) == 1
    queued_task = _InMemoryQueue.pending.pop(0)
    queued_task.func(
        *queued_task.args,
        session_factory=db_session_factory,
        redis_client=fake_redis,
        storage=storage,
    )

    # 3. Verify job status and artifact via API
    get_resp = client.get(f"/api/v1/jobs/{job_id}")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["status"] == "succeeded"
    assert body["result_json"]["echo"] == "e2e-check"
    assert storage.exists(body["artifact_ref"]) is True

    # 4. Submit failing job, run worker, retry via API, and verify recovery
    fail_resp = client.post(
        "/api/v1/jobs",
        json={
            "job_type": "sample",
            "payload": {
                "simulate_failure": True,
                "fail_until_attempt": 1,
                "message": "after-retry",
            },
            "max_retries": 3,
        },
    )
    assert fail_resp.status_code == 202
    fail_job_id = fail_resp.json()["id"]

    fail_task = _InMemoryQueue.pending.pop(0)
    with pytest.raises(RuntimeError):
        execute_job(
            *fail_task.args,
            session_factory=db_session_factory,
            redis_client=fake_redis,
            storage=storage,
        )

    assert client.get(f"/api/v1/jobs/{fail_job_id}").json()["status"] == "failed"

    retry_resp = client.post(f"/api/v1/jobs/{fail_job_id}/retry")
    assert retry_resp.status_code == 202
    assert retry_resp.json()["status"] == "queued"

    retry_task = _InMemoryQueue.pending.pop(0)
    execute_job(
        *retry_task.args,
        session_factory=db_session_factory,
        redis_client=fake_redis,
        storage=storage,
    )
    recovered = client.get(f"/api/v1/jobs/{fail_job_id}").json()
    assert recovered["status"] == "succeeded"
    assert recovered["attempts"] == 2
    assert recovered["result_json"]["echo"] == "after-retry"

    # 5. Submit and cancel a job before worker runs
    cancel_submit = client.post("/api/v1/jobs", json={"job_type": "sample"})
    cancel_job_id = cancel_submit.json()["id"]
    cancel_resp = client.post(f"/api/v1/jobs/{cancel_job_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    list_resp = client.get("/api/v1/jobs")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) >= 3
