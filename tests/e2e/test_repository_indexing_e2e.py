"""End-to-end API -> Worker -> Indexing Status -> Progress Events & Chunks tests."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.api.deps import get_db_session, get_redis
from difflore.api.main import create_app
from difflore.core.config import Settings
from difflore.storage.local import LocalArtifactStorage
from difflore.worker import queue as queue_module
from difflore.worker.tasks import execute_job
from tests.conftest import FakeRedis

pytestmark = pytest.mark.e2e


class _FakeRQJob:
    def __init__(self, job_id: str, func: object, args: tuple[object, ...]) -> None:
        self.id = job_id
        self.func = func
        self.args = args

    def cancel(self) -> None:
        return None


class _InMemoryQueue:
    enqueued: list[_FakeRQJob] = []

    def __init__(self, name: str, connection: object) -> None:
        self.name = name
        self.connection = connection

    def enqueue(self, func: object, *args: object, job_id: str | None = None) -> _FakeRQJob:
        rq_job = _FakeRQJob(job_id=job_id or "fake-rq-id", func=func, args=args)
        _InMemoryQueue.enqueued.append(rq_job)
        return rq_job


def _create_local_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / "main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_repository_indexing_api_and_worker_e2e(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _InMemoryQueue.enqueued.clear()
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)
    fake_redis = FakeRedis()

    repo_dir = tmp_path / "sample_repo"
    _create_local_git_repo(repo_dir)

    artifact_dir = tmp_path / "artifacts"

    def _override_db():
        with db_session_factory() as session:
            yield session

    tmp_settings.ingestion_allow_local_clone = True
    app = create_app(settings=tmp_settings)
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = _override_db

    with TestClient(app) as client:
        reg_resp = client.post(
            "/api/v1/repositories",
            json={"owner": "debkrm", "name": "sample-repo", "default_branch": "main"},
        )
        assert reg_resp.status_code == 201
        repo_id = reg_resp.json()["id"]

        idx_resp = client.post(
            f"/api/v1/repositories/{repo_id}/index",
            json={"clone_url": str(repo_dir), "mode": "incremental"},
        )
        assert idx_resp.status_code == 202
        job_id = idx_resp.json()["id"]

        queued = _InMemoryQueue.enqueued[-1]
        monkeypatch.setenv("INGESTION_ALLOW_LOCAL_CLONE", "true")
        from difflore.core.config import get_settings

        get_settings.cache_clear()
        try:
            execute_job(
                str(queued.args[0]),
                session_factory=db_session_factory,
                redis_client=fake_redis,
                storage=LocalArtifactStorage(artifact_dir),
            )
        finally:
            get_settings.cache_clear()

        status_resp = client.get(f"/api/v1/repositories/{repo_id}/indexing-status")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["indexed_files"] == 1
        assert status_body["total_chunks"] == 1
        assert status_body["latest_job"]["status"] == "succeeded"
        assert len(status_body["recent_events"]) >= 2

        events_resp = client.get(f"/api/v1/jobs/{job_id}/events")
        assert events_resp.status_code == 200
        assert events_resp.json()[-1]["stage"] == "completed"

        sse_resp = client.get(f"/api/v1/jobs/{job_id}/events?stream=true")
        assert sse_resp.status_code == 200
        assert "event: completed" in sse_resp.text

        chunks_resp = client.get(f"/api/v1/repositories/{repo_id}/chunks")
        assert chunks_resp.status_code == 200
        chunks = chunks_resp.json()
        assert len(chunks) == 1
        assert chunks[0]["file_path"] == "main.py"
        assert chunks[0]["symbol_name"] == "hello"
        assert chunks[0]["start_line"] == 1
        assert chunks[0]["end_line"] == 2
