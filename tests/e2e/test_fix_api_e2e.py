"""End-to-end API test for /api/v1/fix proposal mode."""

from __future__ import annotations

import json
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
    (repo_dir / "math_ops.py").write_text(
        "def multiply(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (repo_dir / "test_math_ops.py").write_text(
        "from math_ops import multiply\n\n"
        "def test_multiply() -> None:\n"
        "    assert multiply(3, 4) == 12\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_fix_proposal_api_e2e(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _InMemoryQueue.enqueued.clear()
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)

    repo_dir = tmp_path / "math_repo"
    _create_repo(repo_dir)
    original_content = (repo_dir / "math_ops.py").read_text(encoding="utf-8")

    fake_redis = FakeRedis()
    qdrant_mem = QdrantClient(":memory:")

    tmp_settings.ingestion_allow_local_clone = True
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    proposed_diff = (
        "--- a/math_ops.py\n"
        "+++ b/math_ops.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def multiply(a: int, b: int) -> int:\n"
        "-    return a + b\n"
        "+    return a * b\n"
    )

    def _override_db():
        with db_session_factory() as session:
            yield session

    app = create_app(settings=tmp_settings)
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_qdrant_client] = lambda: qdrant_mem
    app.dependency_overrides[get_llm_adapter] = lambda: DeterministicLLMAdapter(
        scripted_responses=[
            json.dumps(
                {
                    "root_cause": "multiply() uses '+' instead of '*' in math_ops.py.",
                    "unified_diff": proposed_diff,
                    "test_plan": ["Run pytest test_math_ops.py"],
                    "confidence": "high",
                }
            )
        ]
    )

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/repositories",
            json={"owner": "debkrm", "name": "math_repo", "default_branch": "main"},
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

        fix_resp = client.post(
            "/api/v1/fix",
            json={
                "error_input": (
                    "FAILED test_math_ops.py::test_multiply - AssertionError: assert 7 == 12"
                ),
                "repository_id": repo_id,
                "test_target": "test_math_ops.py",
            },
        )
        assert fix_resp.status_code == 200
        body = fix_resp.json()
        assert body["status"] == "diagnosed"
        assert body["bug_category"] == "assertion_test_failure"
        assert body["patch_valid"] is True
        assert body["proposed_diff"] == proposed_diff
        assert body["touched_files"] == ["math_ops.py"]
        assert "test_math_ops.py" in body["selected_tests"]
        assert body["artifact_ref"] is not None

        # Proposal mode must never modify the repository on disk
        assert (repo_dir / "math_ops.py").read_text(encoding="utf-8") == original_content
