"""End-to-end API and Discord bot test for `/api/v1/docs` (Milestone 7)."""

from __future__ import annotations

import json
import shutil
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

_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "evals/fixtures/sample_py_service"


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


def _create_docs_benchmark_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo_dir), check=True)
    shutil.copytree(_FIXTURE_DIR, repo_dir, dirs_exist_ok=True)
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True
    )


def test_docs_propose_approve_and_discord_e2e(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_settings.ingestion_allow_local_clone = True
    repo_dir = tmp_path / "docs_repo"
    _create_docs_benchmark_repo(repo_dir)
    main_sha_before = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    fake_redis = FakeRedis()
    qdrant = QdrantClient(":memory:")
    _InMemoryQueue.enqueued.clear()
    monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)

    docs_diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -7,7 +7,7 @@\n"
        " | Method | Path | Description |\n"
        " | --- | --- | --- |\n"
        " | GET | /v1/jobs | List recent jobs |\n"
        "-| DELETE | /v1/legacy | Removed legacy endpoint |\n"
        "+| GET | /v1/jobs/{job_id} | `JobStatusResponse` "
        "(`src/sample_py_service/api/routes.py#L16`) |\n"
        " \n"
        " ## Testing\n"
    )
    canned_docs_payload = json.dumps(
        {
            "unified_diff": docs_diff,
            "summary": "Document GET /v1/jobs/{job_id} in README.md",
            "commit_message": "docs: document GET /v1/jobs/{job_id}",
            "pr_title": "docs: update README endpoint table",
            "pr_body": "Grounded in src/sample_py_service/api/routes.py#L16.",
        }
    )
    pr_code_diff = (
        "--- a/src/sample_py_service/api/routes.py\n"
        "+++ b/src/sample_py_service/api/routes.py\n"
        "@@ -10,4 +10,4 @@\n"
        ' @router.get("/jobs")\n'
        " def list_jobs() -> list[JobStatusResponse]:\n"
        '     """List recent jobs."""\n'
        "-    return []\n"
        "+    return []\n"
    )
    canned_pr_payload = json.dumps(
        {
            "unified_diff": pr_code_diff,
            "commit_message": "chore: touch routes",
            "pr_title": "chore: touch routes",
            "pr_body": "no-op",
        }
    )
    canned_llm = DeterministicLLMAdapter(
        scripted_responses=[canned_docs_payload, canned_docs_payload, canned_pr_payload]
    )

    def gh_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/pulls") and request.method == "POST":
            return httpx.Response(
                201,
                json={"number": 12, "html_url": "https://github.com/sample-org/docs-repo/pull/12"},
            )
        return httpx.Response(404)

    gh_client = GitHubClient(
        token="ghp_test",
        http_client=httpx.Client(transport=httpx.MockTransport(gh_handler)),
    )

    app = create_app(tmp_settings)

    def override_db():
        with db_session_factory() as db:
            yield db

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_qdrant_client] = lambda: qdrant
    app.dependency_overrides[get_llm_adapter] = lambda: canned_llm
    app.dependency_overrides[get_github_client] = lambda: gh_client
    monkeypatch.setattr("difflore.worker.tasks.get_settings", lambda: tmp_settings)
    get_settings.cache_clear()

    with TestClient(app) as client:
        reg_resp = client.post(
            "/api/v1/repositories",
            json={"owner": "sample-org", "name": "docs-repo", "default_branch": "main"},
        )
        assert reg_resp.status_code == 201
        repo_id = reg_resp.json()["id"]
        ws_id = reg_resp.json()["workspace_id"]

        idx_resp = client.post(
            f"/api/v1/repositories/{repo_id}/index",
            json={"clone_url": str(repo_dir), "branch": "main", "mode": "full"},
        )
        assert idx_resp.status_code == 202
        job_id = idx_resp.json()["id"]

        monkeypatch.setenv("INGESTION_ALLOW_LOCAL_CLONE", "true")
        get_settings.cache_clear()
        try:
            execute_job(
                job_id,
                session_factory=db_session_factory,
                storage=LocalArtifactStorage(tmp_settings.artifact_storage_path),
                redis_client=fake_redis,
            )
        finally:
            get_settings.cache_clear()

        sync_resp = client.post(f"/api/v1/repositories/{repo_id}/embeddings/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["synced_chunks"] > 0

        # Trigger /docs via Discord bot
        discord_calls: list[dict[str, object]] = []

        def discord_handler(request: httpx.Request) -> httpx.Response:
            discord_calls.append({"method": request.method, "url": str(request.url)})
            return httpx.Response(200, json={"ok": True})

        bot = DiscordAskBot(
            bot_token="bot-token",
            application_id="app-123",
            api_base_url="http://testserver",
            discord_client=httpx.Client(transport=httpx.MockTransport(discord_handler)),
            api_client=client,
        )
        bot_reply = bot.handle_interaction(
            {
                "id": "int-docs-1",
                "token": "tok-docs-1",
                "type": 2,
                "user": {"id": "777"},
                "data": {
                    "name": "docs",
                    "options": [
                        {"name": "target", "value": "README.md"},
                        {"name": "repository", "value": "sample-org/docs-repo"},
                    ],
                },
            }
        )
        assert "`/docs` Confirmation Gate" in bot_reply
        assert "README.md" in bot_reply
        assert len(discord_calls) == 2

        # Direct API propose + approve + status
        propose_resp = client.post(
            "/api/v1/docs/propose",
            json={
                "target": "README.md",
                "repository": "sample-org/docs-repo",
                "user_external_id": "discord:777",
            },
        )
        assert propose_resp.status_code == 200
        prop_data = propose_resp.json()
        proposal_id = prop_data["proposal_id"]
        assert prop_data["status"] == "awaiting_approval"
        assert prop_data["touched_files"] == ["README.md"]
        assert "GET /v1/jobs/{job_id}" in prop_data["discovery"]["missing_routes"]
        assert "DELETE /v1/legacy" in prop_data["discovery"]["stale_routes"]

        approve_resp = client.post(
            f"/api/v1/docs/{proposal_id}/approve",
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
        assert app_data["test_before_passed"] is True
        assert app_data["test_after_passed"] is True
        assert app_data["pr_url"] == "https://github.com/sample-org/docs-repo/pull/12"

        status_resp = client.get(f"/api/v1/docs/{proposal_id}", params={"workspace_id": ws_id})
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "executed"

        # Verify /docs endpoints reject /pr proposals (kind != "docs")
        pr_propose = client.post(
            "/api/v1/pr/propose",
            json={"task": "Touch routes", "repository": "sample-org/docs-repo"},
        )
        assert pr_propose.status_code == 200
        pr_proposal_id = pr_propose.json()["proposal_id"]
        assert (
            client.get(f"/api/v1/docs/{pr_proposal_id}", params={"workspace_id": ws_id}).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/docs/{pr_proposal_id}/approve",
                json={"approved": True, "user_external_id": "system:default"},
            ).status_code
            == 404
        )

    main_sha_after = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert main_sha_after == main_sha_before
