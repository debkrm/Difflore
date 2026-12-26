"""End-to-end API and Discord bot test for `/api/v1/pr` (Milestone 6)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter
from difflore.api.deps import (
    get_db_session,
    get_github_client,
    get_llm_adapter,
    get_qdrant_client,
    get_redis,
)
from difflore.api.main import create_app
from difflore.bot.discord_bot import DiscordAskBot
from difflore.core.config import Settings, get_settings
from difflore.pr.github import GitHubClient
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
    (repo_dir / "http_client.py").write_text(
        "def get_status() -> int:\n    return 200\n",
        encoding="utf-8",
    )
    (repo_dir / "test_http_client.py").write_text(
        "from http_client import get_status\n\n"
        "def test_get_status() -> None:\n"
        "    assert get_status() == 200\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_pr_propose_and_approve_api_e2e(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _InMemoryQueue.enqueued.clear()
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)

    repo_dir = tmp_path / "http_repo"
    _create_repo(repo_dir)
    main_head_before = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo_dir), check=True, capture_output=True, text=True
    ).stdout.strip()

    fake_redis = FakeRedis()
    qdrant_mem = QdrantClient(":memory:")
    tmp_settings.ingestion_allow_local_clone = True
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64
    tmp_settings.pr_push_enabled = False

    retry_diff = (
        "--- a/http_client.py\n"
        "+++ b/http_client.py\n"
        "@@ -1,2 +1,4 @@\n"
        " def get_status() -> int:\n"
        "+    for _ in range(3):\n"
        "+        return 200\n"
        "-    return 200\n"
        "+    return 200\n"
    )
    llm = DeterministicLLMAdapter(
        scripted_responses=[
            json.dumps(
                {
                    "unified_diff": retry_diff,
                    "commit_message": "feat: add retry loop to get_status",
                    "pr_title": "feat: add retry loop",
                    "pr_body": "Adds 3-attempt retry loop.",
                }
            )
        ]
    )
    gh = GitHubClient(
        token="ghp_e2e",
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    201,
                    json={
                        "number": 99,
                        "html_url": "https://github.com/acme/http-repo/pull/99",
                        "state": "open",
                        "title": "feat: add retry loop",
                    },
                )
            )
        ),
    )

    app = create_app(tmp_settings)

    def _override_db():
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_qdrant_client] = lambda: qdrant_mem
    app.dependency_overrides[get_llm_adapter] = lambda: llm
    app.dependency_overrides[get_github_client] = lambda: gh

    client = TestClient(app)

    # 1. Register & index repository
    reg = client.post(
        "/api/v1/repositories",
        json={"owner": "acme", "name": "http-repo", "default_branch": "main"},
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

    # 2. Propose PR change
    propose_resp = client.post(
        "/api/v1/pr/propose",
        json={
            "task": "Add retry logic to get_status",
            "repository": "acme/http-repo",
            "branch": "main",
            "working_branch": "difflore/retry-http",
            "test_command": "pytest -q",
        },
    )
    assert propose_resp.status_code == 200, propose_resp.text
    prop_data = propose_resp.json()
    assert prop_data["status"] == "awaiting_approval"
    proposal_id = prop_data["proposal_id"]

    # 3. Approve and execute (explicit workspace owner identity)
    approve_resp = client.post(
        f"/api/v1/pr/{proposal_id}/approve",
        json={
            "approved": True,
            "clone_url": str(repo_dir),
            "push_branch": False,
            "user_external_id": "system:default",
        },
    )
    assert approve_resp.status_code == 200, approve_resp.text
    app_data = approve_resp.json()
    assert app_data["status"] == "pr_created"
    assert app_data["pr_url"] == "https://github.com/acme/http-repo/pull/99"
    assert app_data["pr_number"] == 99
    assert app_data["test_before_passed"] is True
    assert app_data["test_after_passed"] is True
    assert app_data["commit_sha"] is not None

    # 4. Poll status endpoint (requires workspace_id)
    assert client.get(f"/api/v1/pr/{proposal_id}").status_code == 422
    assert (
        client.get(
            f"/api/v1/pr/{proposal_id}",
            params={"workspace_id": "00000000-0000-0000-0000-000000000000"},
        ).status_code
        == 404
    )
    status_resp = client.get(
        f"/api/v1/pr/{proposal_id}",
        params={"workspace_id": app_data["workspace_id"]},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "executed"

    # 5. Verify original repo main branch is untouched
    main_head_after = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo_dir), check=True, capture_output=True, text=True
    ).stdout.strip()
    assert main_head_after == main_head_before

    # 6. Verify Discord /pr slash command + button approval interaction
    discord_calls: list[tuple[str, dict[str, object]]] = []

    def discord_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        discord_calls.append((str(req.url), body))
        return httpx.Response(200, json={})

    def api_handler(req: httpx.Request) -> httpx.Response:
        if str(req.url).endswith("/approve"):
            return httpx.Response(
                200,
                json={
                    "proposal_id": proposal_id,
                    "repository": "acme/http-repo",
                    "base_branch": "main",
                    "working_branch": "difflore/retry-http",
                    "status": "pr_created",
                    "test_before_passed": True,
                    "test_after_passed": True,
                    "pr_url": "https://github.com/acme/http-repo/pull/99",
                },
            )
        return httpx.Response(
            200,
            json={
                "proposal_id": proposal_id,
                "repository": "acme/http-repo",
                "base_branch": "main",
                "working_branch": "difflore/retry-http",
                "status": "awaiting_approval",
                "touched_files": ["http_client.py"],
                "action_bundle": {"test_command": "pytest -q"},
                "proposed_diff": retry_diff,
            },
        )

    bot = DiscordAskBot(
        bot_token="bot-tok",
        application_id="app-123",
        discord_client=httpx.Client(transport=httpx.MockTransport(discord_handler)),
        api_client=httpx.Client(transport=httpx.MockTransport(api_handler), base_url="http://api"),
    )
    reply = bot.handle_interaction(
        {
            "id": "i1",
            "token": "t1",
            "type": 2,
            "data": {"name": "pr", "options": [{"name": "task", "value": "Add retry"}]},
            "user": {"id": "42"},
        }
    )
    assert proposal_id in reply
    assert "http_client.py" in reply
    assert discord_calls[-1][1].get("components")

    btn_reply = bot.handle_interaction(
        {
            "id": "i2",
            "token": "t2",
            "type": 3,
            "data": {"custom_id": f"pr_approve:{proposal_id}"},
            "user": {"id": "42"},
        }
    )
    assert "https://github.com/acme/http-repo/pull/99" in btn_reply
    assert discord_calls[-1][1].get("components") == []
