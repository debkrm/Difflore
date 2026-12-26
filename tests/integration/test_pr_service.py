"""Integration tests for PrService proposal, approval, test execution, and PR creation."""

from __future__ import annotations

import json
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
from difflore.pr.github import GitHubClient
from difflore.pr.service import PrApproveParams, PrProposeParams, PrService
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.indexer import RepositoryIndexer
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.local import LocalArtifactStorage
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration


def _create_bare_and_seed_repo(tmp_path: Path) -> tuple[Path, Path]:
    bare_dir = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(bare_dir)], check=True, capture_output=True
    )

    work_dir = tmp_path / "seed"
    subprocess.run(["git", "clone", str(bare_dir), str(work_dir)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(work_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(work_dir), check=True)
    (work_dir / "client.py").write_text(
        "def fetch_data(attempts: int = 1) -> str:\n    return 'ok'\n",
        encoding="utf-8",
    )
    (work_dir / "test_client.py").write_text(
        "from client import fetch_data\n\n"
        "def test_fetch_data() -> None:\n"
        "    assert fetch_data() == 'ok'\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(work_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(work_dir), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "main"], cwd=str(work_dir), check=True, capture_output=True
    )
    return bare_dir, work_dir


def _build_retrieval(tmp_settings: Settings) -> RetrievalService:
    cache = CacheStore(FakeRedis())
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(
        QdrantClient(":memory:"), collection_name="test_pr", embedding_dimension=64
    )
    return RetrievalService(store=store, embedder=embedder, cache=cache, settings=tmp_settings)


def test_pr_service_propose_approve_and_abort_on_test_failure(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.ingestion_allow_local_clone = True
    bare_dir, _seed_dir = _create_bare_and_seed_repo(tmp_path)
    main_sha_before = subprocess.run(
        ["git", "--git-dir", str(bare_dir), "rev-parse", "refs/heads/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    retrieval = _build_retrieval(tmp_settings)
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    with db_session_factory() as db:
        user = User(external_id="discord:user-1", username="user-1")
        db.add(user)
        db.flush()
        ws = Workspace(name="Default", slug="default", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="acme",
            name="retry-demo",
            full_name="acme/retry-demo",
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

        good_diff = (
            "--- a/client.py\n"
            "+++ b/client.py\n"
            "@@ -1,2 +1,4 @@\n"
            " def fetch_data(attempts: int = 1) -> str:\n"
            "+    for _ in range(max(1, attempts)):\n"
            "+        return 'ok'\n"
            "-    return 'ok'\n"
            "+    return 'ok'\n"
        )
        llm = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "unified_diff": good_diff,
                        "commit_message": "feat: add retry loop to fetch_data",
                        "pr_title": "feat: add retry loop to fetch_data",
                        "pr_body": "Adds bounded retry loop.",
                    }
                )
            ]
        )
        gh = GitHubClient(
            token="ghp_test",
            http_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        201,
                        json={
                            "number": 7,
                            "html_url": "https://github.com/acme/retry-demo/pull/7",
                            "state": "open",
                            "title": "feat: add retry loop to fetch_data",
                        },
                    )
                )
            ),
        )
        svc = PrService(
            retrieval_service=retrieval,
            llm=llm,
            storage=storage,
            github_client=gh,
            settings=tmp_settings,
        )

        proposal = svc.propose_change(
            db,
            PrProposeParams(
                task="Add retry logic to fetch_data",
                request_id="req-pr-1",
                repository_id=repo.id,
                branch_name="main",
                working_branch="difflore/add-retry",
                test_command="pytest -q",
                user_external_id="discord:user-1",
            ),
        )
        assert proposal.status == "awaiting_approval"
        assert storage.exists(proposal.artifact_ref)

        exec_res = svc.approve_and_execute(
            db,
            PrApproveParams(
                proposal_id=proposal.proposal_id,
                approved=True,
                request_id="req-pr-1-exec",
                clone_url=str(bare_dir),
                push_branch=True,
                user_external_id="discord:user-1",
            ),
        )
        assert exec_res.status == "pr_created"
        assert exec_res.pr_url == "https://github.com/acme/retry-demo/pull/7"
        assert exec_res.pr_number == 7
        assert exec_res.test_before_passed is True
        assert exec_res.test_after_passed is True
        assert exec_res.commit_sha is not None
        assert len(exec_res.artifact_refs) == 3
        for ref in exec_res.artifact_refs:
            assert storage.exists(ref)

        # Verify main branch on bare origin is untouched, while working branch was pushed
        main_sha_after = subprocess.run(
            ["git", "--git-dir", str(bare_dir), "rev-parse", "refs/heads/main"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert main_sha_after == main_sha_before

        audit_tools = [
            e.tool_name
            for e in db.scalars(select(AuditEvent).where(AuditEvent.request_id == "req-pr-1-exec"))
        ]
        assert "create_branch" in audit_tools
        assert "apply_patch" in audit_tools
        assert "git_commit" in audit_tools
        assert "open_pull_request" in audit_tools

        # Now test abort when post-change tests fail
        bad_diff = (
            "--- a/client.py\n"
            "+++ b/client.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def fetch_data(attempts: int = 1) -> str:\n"
            "-    return 'ok'\n"
            "+    return 'broken'\n"
        )
        llm_bad = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "unified_diff": bad_diff,
                        "commit_message": "feat: break fetch_data",
                        "pr_title": "feat: break fetch_data",
                    }
                )
            ]
        )
        svc_bad = PrService(
            retrieval_service=retrieval,
            llm=llm_bad,
            storage=storage,
            github_client=gh,
            settings=tmp_settings,
        )
        bad_prop = svc_bad.propose_change(
            db,
            PrProposeParams(
                task="Modify fetch_data",
                request_id="req-pr-bad",
                repository_id=repo.id,
                branch_name="main",
                working_branch="difflore/bad-change",
                test_command="pytest -q",
                user_external_id="discord:user-1",
            ),
        )
        # Unauthorized non-member user cannot approve or reject
        with pytest.raises(ValidationError):
            svc_bad.approve_and_execute(
                db,
                PrApproveParams(
                    proposal_id=bad_prop.proposal_id,
                    approved=True,
                    request_id="req-unauth",
                    clone_url=str(bare_dir),
                    push_branch=True,
                    user_external_id="discord:intruder-999",
                ),
            )
        # Missing user identity is rejected
        with pytest.raises(ValidationError):
            svc_bad.approve_and_execute(
                db,
                PrApproveParams(
                    proposal_id=bad_prop.proposal_id,
                    approved=True,
                    request_id="req-anon",
                    clone_url=str(bare_dir),
                ),
            )
        # Workspace-scoped get_proposal rejects mismatched workspace
        with pytest.raises(NotFoundError):
            svc_bad.get_proposal(db, bad_prop.proposal_id, workspace_id=repo.id)

        bad_exec = svc_bad.approve_and_execute(
            db,
            PrApproveParams(
                proposal_id=bad_prop.proposal_id,
                approved=True,
                request_id="req-pr-bad-exec",
                clone_url=str(bare_dir),
                push_branch=True,
                user_external_id="discord:user-1",
            ),
        )
        assert bad_exec.status == "failed"
        assert bad_exec.test_before_passed is True
        assert bad_exec.test_after_passed is False
        assert bad_exec.commit_sha is None
        assert bad_exec.pr_url is None
        assert bad_exec.rollback_guidance
