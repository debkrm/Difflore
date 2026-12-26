"""End-to-end API test: register -> index -> sync embeddings -> hybrid retrieval search."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.api.deps import get_db_session, get_qdrant_client, get_redis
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


def _create_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / "calc.py").write_text(
        "def compute_invoice_total(subtotal: float, tax: float) -> float:\n"
        "    if subtotal < 0:\n"
        "        raise ValueError('subtotal cannot be negative')\n"
        "    return subtotal + tax\n",
        encoding="utf-8",
    )
    (repo_dir / "README.md").write_text(
        "# Billing\n\nUse compute_invoice_total to calculate totals.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_retrieval_sync_and_hybrid_search_e2e(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _InMemoryQueue.enqueued.clear()
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)

    repo_dir = tmp_path / "billing_repo"
    _create_repo(repo_dir)

    fake_redis = FakeRedis()
    qdrant_mem = QdrantClient(":memory:")

    tmp_settings.ingestion_allow_local_clone = True
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    def _override_db():
        with db_session_factory() as session:
            yield session

    app = create_app(settings=tmp_settings)
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_qdrant_client] = lambda: qdrant_mem

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/repositories",
            json={"owner": "debkrm", "name": "billing", "default_branch": "main"},
        )
        assert reg.status_code == 201
        repo_id = reg.json()["id"]

        idx_resp = client.post(
            f"/api/v1/repositories/{repo_id}/index",
            json={"clone_url": str(repo_dir), "mode": "incremental"},
        )
        assert idx_resp.status_code == 202

        queued = _InMemoryQueue.enqueued[-1]
        monkeypatch.setenv("INGESTION_ALLOW_LOCAL_CLONE", "true")
        from difflore.core.config import get_settings

        get_settings.cache_clear()
        try:
            execute_job(
                str(queued.args[0]),
                session_factory=db_session_factory,
                redis_client=fake_redis,
                storage=LocalArtifactStorage(tmp_settings.artifact_storage_path),
            )
        finally:
            get_settings.cache_clear()

        sync_resp = client.post(f"/api/v1/repositories/{repo_id}/embeddings/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["synced_chunks"] == 2

        search_resp = client.post(
            "/api/v1/retrieval/search",
            json={
                "query": "compute_invoice_total",
                "mode": "hybrid",
                "repository_id": repo_id,
                "top_k": 5,
            },
        )
        assert search_resp.status_code == 200
        body = search_resp.json()
        assert body["cached"] is False
        assert body["results"][0]["file_path"] == "calc.py"
        assert body["results"][0]["symbol_name"] == "compute_invoice_total"
        assert body["citations"][0]["start_line"] == 1
        assert "calc.py:1-4" in body["context_text"]

        cached_resp = client.post(
            "/api/v1/retrieval/search",
            json={
                "query": "compute_invoice_total",
                "mode": "hybrid",
                "repository_id": repo_id,
                "top_k": 5,
            },
        )
        assert cached_resp.status_code == 200
        assert cached_resp.json()["cached"] is True
