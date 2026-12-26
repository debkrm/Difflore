"""Integration tests for DocsService proposal, validation, and M6 PR delivery."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter
from difflore.core.config import Settings
from difflore.core.errors import NotFoundError, ValidationError
from difflore.core.redis_client import CacheStore
from difflore.db.models import AuditEvent, Branch, Repository, User, Workspace
from difflore.docs.service import DocsProposeParams, DocsService
from difflore.pr.github import GitHubClient
from difflore.pr.service import PrApproveParams, PrService
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.indexer import RepositoryIndexer
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.local import LocalArtifactStorage
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration

_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "evals/fixtures/sample_py_service"


def _create_benchmark_repo_from_fixture(tmp_path: Path) -> Path:
    bare_dir = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(bare_dir)], check=True, capture_output=True
    )

    work_dir = tmp_path / "seed"
    subprocess.run(["git", "clone", str(bare_dir), str(work_dir)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(work_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(work_dir), check=True)
    shutil.copytree(_FIXTURE_DIR, work_dir, dirs_exist_ok=True)
    subprocess.run(["git", "add", "."], cwd=str(work_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(work_dir), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "main"], cwd=str(work_dir), check=True, capture_output=True
    )
    return bare_dir


def _build_retrieval(tmp_settings: Settings) -> RetrievalService:
    cache = CacheStore(FakeRedis())
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(
        QdrantClient(":memory:"), collection_name="test_docs", embedding_dimension=64
    )
    return RetrievalService(store=store, embedder=embedder, cache=cache, settings=tmp_settings)


def test_docs_service_m00_benchmark_propose_and_deliver_via_m6_pr(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.ingestion_allow_local_clone = True
    bare_dir = _create_benchmark_repo_from_fixture(tmp_path)
    main_sha_before = subprocess.run(
        ["git", "--git-dir", str(bare_dir), "rev-parse", "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    retrieval = _build_retrieval(tmp_settings)
    storage = LocalArtifactStorage(tmp_settings.artifact_storage_path)

    with db_session_factory() as db:
        user = User(
            external_id="discord:docs-user",
            username="docs-user",
            display_name="Docs User",
        )
        db.add(user)
        db.flush()
        ws = Workspace(name="docs-ws", slug="docs-ws", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="sample-org",
            name="sample-py-service",
            full_name="sample-org/sample-py-service",
            default_branch="main",
        )
        db.add(repo)
        db.commit()

        indexer = RepositoryIndexer(db, storage)
        indexer.index_repository(
            repository_id=repo.id,
            clone_url=str(bare_dir),
            branch_name="main",
            allow_local=True,
        )
        branch = db.scalar(select(Branch).where(Branch.repository_id == repo.id))
        assert branch is not None
        retrieval.sync_repository_chunks(db, repository_id=repo.id, branch_id=branch.id)

        valid_docs_diff = (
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
        llm = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "unified_diff": valid_docs_diff,
                        "summary": "Update README.md endpoint table for GET /v1/jobs/{job_id}.",
                        "commit_message": "docs: update API endpoint table in README",
                        "pr_title": "docs: sync README API table with routes.py",
                        "pr_body": "Grounded update citing src/sample_py_service/api/routes.py.",
                    }
                )
            ]
        )
        docs_svc = DocsService(
            retrieval_service=retrieval,
            llm=llm,
            storage=storage,
            settings=tmp_settings,
        )
        proposal = docs_svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                instructions=(
                    "Update API endpoint table in README.md to match current FastAPI routes."
                ),
                request_id="req-docs-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
                working_branch="difflore/docs-readme",
            ),
        )
        assert proposal.status == "awaiting_approval"
        assert proposal.touched_files == ["README.md"]
        assert proposal.citations
        assert "GET /v1/jobs/{job_id}" in proposal.discovery["missing_routes"]
        assert "DELETE /v1/legacy" in proposal.discovery["stale_routes"]
        assert "JobStatusResponse" in proposal.discovery["missing_schemas"]
        assert "| GET | /v1/jobs/{job_id} |" in proposal.proposed_diff
        assert proposal.action_bundle["kind"] == "docs"
        assert (tmp_settings.artifact_storage_path / "docs/req-docs-1/proposed.diff").exists()
        assert (tmp_settings.artifact_storage_path / "docs/req-docs-1/discovery.json").exists()

        # Non-existent target or bare fragment fails safely with missing_target details
        for bad_target in ("nonexistent/module.py", "py"):
            with pytest.raises(NotFoundError, match="not found in indexed repository"):
                docs_svc.propose_docs(
                    db,
                    DocsProposeParams(
                        target=bad_target,
                        request_id=f"req-docs-missing-{bad_target}",
                        workspace_id=ws.id,
                        repository_id=repo.id,
                        user_id=user.id,
                    ),
                )

        # Reuse M6 PrService to approve, run tests, commit, and open PR
        def gh_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/pulls") and request.method == "POST":
                return httpx.Response(
                    201,
                    json={
                        "number": 7,
                        "html_url": "https://github.com/sample-org/sample-py-service/pull/7",
                    },
                )
            return httpx.Response(404)

        gh_client = GitHubClient(
            token="ghp_test",
            http_client=httpx.Client(transport=httpx.MockTransport(gh_handler)),
        )
        pr_svc = PrService(
            retrieval_service=retrieval,
            llm=llm,
            storage=storage,
            github_client=gh_client,
            settings=tmp_settings,
        )
        result = pr_svc.approve_and_execute(
            db,
            PrApproveParams(
                proposal_id=proposal.proposal_id,
                approved=True,
                request_id="req-docs-approve-1",
                clone_url=str(bare_dir),
                push_branch=True,
                user_id=user.id,
            ),
        )
        assert result.status == "pr_created"
        assert result.test_before_passed is True
        assert result.test_after_passed is True
        assert result.pr_url == "https://github.com/sample-org/sample-py-service/pull/7"

        audits = list(
            db.scalars(select(AuditEvent).where(AuditEvent.approval_id == proposal.approval_id))
        )
        assert {a.tool_name for a in audits} >= {
            "create_branch",
            "apply_patch",
            "run_tests",
            "git_commit",
            "open_pull_request",
        }

    main_sha_after = subprocess.run(
        ["git", "--git-dir", str(bare_dir), "rev-parse", "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert main_sha_after == main_sha_before


def test_docs_service_rejects_code_modification_diff(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.ingestion_allow_local_clone = True
    bare_dir = _create_benchmark_repo_from_fixture(tmp_path)
    retrieval = _build_retrieval(tmp_settings)

    with db_session_factory() as db:
        user = User(
            external_id="discord:docs-reject",
            username="docs-reject",
            display_name="Docs Reject",
        )
        db.add(user)
        db.flush()
        ws = Workspace(name="docs-reject-ws", slug="docs-reject-ws", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="sample-org",
            name="sample-py-service-2",
            full_name="sample-org/sample-py-service-2",
            default_branch="main",
        )
        db.add(repo)
        db.commit()

        storage = LocalArtifactStorage(tmp_settings.artifact_storage_path)
        indexer = RepositoryIndexer(db, storage)
        indexer.index_repository(
            repository_id=repo.id,
            clone_url=str(bare_dir),
            branch_name="main",
            allow_local=True,
        )
        branch = db.scalar(select(Branch).where(Branch.repository_id == repo.id))
        assert branch is not None
        retrieval.sync_repository_chunks(db, repository_id=repo.id, branch_id=branch.id)

        bad_diff = (
            "--- a/src/sample_py_service/api/routes.py\n"
            "+++ b/src/sample_py_service/api/routes.py\n"
            "@@ -10,3 +10,3 @@\n"
            " def list_jobs() -> list[JobStatusResponse]:\n"
            '     """List recent jobs."""\n'
            "-    return []\n"
            "+    return [JobStatusResponse(job_id='x', status='ok', progress=1)]\n"
        )
        llm = DeterministicLLMAdapter(
            scripted_responses=[json.dumps({"unified_diff": bad_diff, "summary": "bad"})]
        )
        docs_svc = DocsService(
            retrieval_service=retrieval,
            llm=llm,
            storage=storage,
            settings=tmp_settings,
        )
        with pytest.raises(ValidationError, match="only modify documentation files"):
            docs_svc.propose_docs(
                db,
                DocsProposeParams(
                    target="README",
                    request_id="req-docs-bad",
                    workspace_id=ws.id,
                    repository_id=repo.id,
                    user_id=user.id,
                ),
            )
