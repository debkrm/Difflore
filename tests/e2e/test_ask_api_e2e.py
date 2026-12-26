"""End-to-end API tests for /api/v1/ask, /api/v1/ask/stream (SSE), and conversation history."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter
from difflore.api.deps import get_db_session, get_llm_adapter, get_qdrant_client, get_redis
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
    (repo_dir / "billing.py").write_text(
        "def compute_invoice_total(subtotal: float, tax: float) -> float:\n"
        "    if subtotal < 0:\n"
        "        raise ValueError('subtotal cannot be negative')\n"
        "    return subtotal + tax\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_ask_and_sse_stream_e2e(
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
    tmp_settings.llm_provider = "deterministic"

    def _override_db():
        with db_session_factory() as session:
            yield session

    app = create_app(settings=tmp_settings)
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_qdrant_client] = lambda: qdrant_mem
    app.dependency_overrides[get_llm_adapter] = lambda: DeterministicLLMAdapter()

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
                storage=LocalArtifactStorage(tmp_settings.artifact_storage_path),
                redis_client=fake_redis,
            )
        finally:
            get_settings.cache_clear()

        sync_resp = client.post(f"/api/v1/repositories/{repo_id}/embeddings/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["synced_chunks"] >= 1

        # 1. Synchronous /api/v1/ask
        ask_resp = client.post(
            "/api/v1/ask",
            json={
                "question": "How does compute_invoice_total work?",
                "repository_id": repo_id,
            },
        )
        assert ask_resp.status_code == 200
        body = ask_resp.json()
        assert body["status"] == "completed"
        assert body["repository"] == "debkrm/billing"
        assert body["citations"][0]["file_path"] == "billing.py"
        assert "billing.py#L1-L4" in body["answer"]
        conv_id = body["conversation_id"]

        # 2. Conversation history persisted & scoped
        hist_resp = client.get(f"/api/v1/conversations/{conv_id}/messages")
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()) == 2

        cross_user = client.get(
            f"/api/v1/conversations/{conv_id}/messages",
            params={"user_external_id": "discord:attacker"},
        )
        assert cross_user.status_code == 404

        # 3. SSE streaming /api/v1/ask/stream
        with client.stream(
            "POST",
            "/api/v1/ask/stream",
            json={
                "question": "Where is compute_invoice_total defined?",
                "repository_id": repo_id,
                "conversation_id": conv_id,
            },
        ) as stream_resp:
            assert stream_resp.status_code == 200
            raw_stream = "".join(stream_resp.iter_text())

        assert "event: status" in raw_stream
        assert '"stage": "retrieving"' in raw_stream
        assert '"stage": "synthesizing"' in raw_stream
        assert "event: plan" in raw_stream
        assert "event: tool_call" in raw_stream
        assert "event: observation" in raw_stream
        assert "event: final" in raw_stream
        assert "billing.py" in raw_stream
