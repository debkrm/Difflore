"""Integration regression tests for v1.2 PR 2 /fix, /pr, and /docs grounding upgrades."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter, LLMMessage, LLMResponse
from difflore.core.config import Settings
from difflore.core.redis_client import CacheStore
from difflore.db.models import (
    ActionApproval,
    Branch,
    CodeChunk,
    IndexedFile,
    Repository,
    User,
    Workspace,
)
from difflore.docs.service import DocsProposeParams, DocsService
from difflore.fix.service import FixRequestParams, FixService
from difflore.pr.github import GitHubClient
from difflore.pr.service import PrApproveParams, PrProposeParams, PrService
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.local import LocalArtifactStorage
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration


def _create_multiline_git_repo(tmp_path: Path) -> Path:
    bare_dir = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(bare_dir)], check=True, capture_output=True
    )
    work_dir = tmp_path / "seed"
    subprocess.run(["git", "clone", str(bare_dir), str(work_dir)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(work_dir), check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(work_dir), check=True)
    (work_dir / "README.md").write_text(
        "# Demo Service\n\nOverview.\n\n## Endpoints\n\n- TBD\n",
        encoding="utf-8",
    )
    (work_dir / "src").mkdir()
    (work_dir / "src" / "service.py").write_text(
        '"""Service module."""\n\n'
        "def helper() -> str:\n"
        "    return 'helper'\n\n\n"
        "def fetch_status(retries: int = 1) -> dict[str, object]:\n"
        "    return {'ok': False, 'retries': retries}\n",
        encoding="utf-8",
    )
    (work_dir / "tests").mkdir()
    (work_dir / "tests" / "test_service.py").write_text(
        "from src.service import fetch_status\n\n"
        "def test_fetch_status() -> None:\n"
        "    assert fetch_status()['ok'] is True\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(work_dir), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=str(work_dir), check=True, capture_output=True
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "main"], cwd=str(work_dir), check=True, capture_output=True
    )
    return bare_dir


def _seed_multichunk_repo(
    db: Session,
    retrieval: RetrievalService,
    storage: LocalArtifactStorage,
    *,
    repo_name: str,
) -> tuple[Workspace, User, Repository, Branch]:
    user = User(external_id=f"discord:{repo_name}", username=repo_name)
    db.add(user)
    db.flush()
    ws = Workspace(name=f"WS-{repo_name}", slug=f"ws-{repo_name}", owner_user_id=user.id)
    db.add(ws)
    db.flush()
    repo = Repository(
        workspace_id=ws.id,
        provider="github",
        owner="debkrm",
        name=repo_name,
        full_name=f"debkrm/{repo_name}",
        default_branch="main",
    )
    db.add(repo)
    db.flush()
    branch = Branch(repository_id=repo.id, name="main", head_commit_sha="feedbeef12345678")
    db.add(branch)
    db.flush()

    svc_text = (
        '"""Service module."""\n\n'
        "def helper() -> str:\n"
        "    return 'helper'\n\n\n"
        "def fetch_status(retries: int = 1) -> dict[str, object]:\n"
        "    return {'ok': False, 'retries': retries}\n"
    )
    readme_text = "# Demo Service\n\nOverview.\n\n## Endpoints\n\n- TBD\n"
    test_text = (
        "from src.service import fetch_status\n\n"
        "def test_fetch_status() -> None:\n"
        "    assert fetch_status()['ok'] is True\n"
    )

    f_svc = IndexedFile(
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedbeef12345678",
        file_path="src/service.py",
        content_sha256="1" * 64,
        language="python",
        size_bytes=len(svc_text),
        line_count=8,
        status="indexed",
    )
    f_readme = IndexedFile(
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedbeef12345678",
        file_path="README.md",
        content_sha256="2" * 64,
        language="markdown",
        size_bytes=len(readme_text),
        line_count=7,
        status="indexed",
    )
    f_test = IndexedFile(
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedbeef12345678",
        file_path="tests/test_service.py",
        content_sha256="3" * 64,
        language="python",
        size_bytes=len(test_text),
        line_count=4,
        status="indexed",
    )
    db.add_all([f_svc, f_readme, f_test])
    db.flush()

    # Deliberately create overlapping module + function chunks to verify line alignment
    db.add_all(
        [
            CodeChunk(
                indexed_file_id=f_svc.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="feedbeef12345678",
                file_path="src/service.py",
                chunk_index=0,
                symbol_name="service.py",
                symbol_type="module",
                language="python",
                start_line=1,
                end_line=8,
                content=svc_text,
                content_sha256="4" * 64,
            ),
            CodeChunk(
                indexed_file_id=f_svc.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="feedbeef12345678",
                file_path="src/service.py",
                chunk_index=1,
                symbol_name="fetch_status",
                symbol_type="function",
                language="python",
                start_line=7,
                end_line=8,
                content=(
                    "def fetch_status(retries: int = 1) -> dict[str, object]:\n"
                    "    return {'ok': False, 'retries': retries}\n"
                ),
                content_sha256="5" * 64,
            ),
            CodeChunk(
                indexed_file_id=f_readme.id,
                repository_id=repo.id,
                branch_id=branch.id,
                commit_sha="feedbeef12345678",
                file_path="README.md",
                chunk_index=0,
                symbol_name="README.md",
                symbol_type="document",
                language="markdown",
                start_line=1,
                end_line=7,
                content=readme_text,
                content_sha256="6" * 64,
            ),
        ]
    )
    db.commit()

    storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/src/service.py", svc_text.encode())
    storage.write_bytes(f"repos/{repo.id}/{branch.id}/files/README.md", readme_text.encode())
    storage.write_bytes(
        f"repos/{repo.id}/{branch.id}/files/tests/test_service.py", test_text.encode()
    )
    retrieval.sync_repository_chunks(db, repo.id, branch_id=branch.id)
    return ws, user, repo, branch


def test_fix_pr_and_docs_receive_numbered_views_and_validate_braced_diffs(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.ingestion_allow_local_clone = True
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    bare_dir = _create_multiline_git_repo(tmp_path)
    qdrant = QdrantClient(":memory:")
    retrieval = RetrievalService(
        store=QdrantChunkStore(qdrant, collection_name="test_v12_pr2", embedding_dimension=64),
        embedder=HashEmbeddingAdapter(dimension=64),
        cache=CacheStore(FakeRedis()),
        settings=tmp_settings,
    )
    storage = LocalArtifactStorage(tmp_settings.artifact_storage_path)

    true_line_diff = (
        "--- a/src/service.py\n"
        "+++ b/src/service.py\n"
        "@@ -7,2 +7,2 @@\n"
        " def fetch_status(retries: int = 1) -> dict[str, object]:\n"
        "-    return {'ok': False, 'retries': retries}\n"
        "+    return {'ok': True, 'retries': retries}\n"
    )
    docs_line_diff = (
        "--- a/README.md\n"
        "+++ b/README.md\n"
        "@@ -5,3 +5,3 @@\n"
        " ## Endpoints\n"
        " \n"
        "-- TBD\n"
        "+- `fetch_status` (`src/service.py#L7-L8`)\n"
    )

    class _RecordingLLM(DeterministicLLMAdapter):
        def __init__(self, responses: list[str]) -> None:
            super().__init__(scripted_responses=responses)
            self.calls: list[tuple[list[LLMMessage], bool]] = []

        def generate(
            self,
            messages: list[LLMMessage],
            *,
            max_tokens: int = 1024,
            temperature: float = 0.1,
            json_mode: bool = False,
        ) -> LLMResponse:
            self.calls.append((list(messages), json_mode))
            return super().generate(
                messages, max_tokens=max_tokens, temperature=temperature, json_mode=json_mode
            )

    with db_session_factory() as db:
        ws, user, repo, branch = _seed_multichunk_repo(
            db, retrieval, storage, repo_name="v12-pr2-demo"
        )
        # Align branch commit SHA with actual bare_dir main HEAD for TaskGitWorkspace
        head_sha = subprocess.run(
            ["git", "--git-dir", str(bare_dir), "rev-parse", "refs/heads/main"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        branch.head_commit_sha = head_sha
        db.commit()

        # 1. /fix receives numbered file view and parses fenced diff with `{...}` braces
        fix_llm = _RecordingLLM(
            [
                "```json\n"
                + json.dumps(
                    {
                        "root_cause": (
                            f"fetch_status returns False "
                            f"[debkrm/v12-pr2-demo@{head_sha[:8]}:src/service.py#L7-L8]."
                        ),
                        "unified_diff": f"```diff\n{true_line_diff}```",
                        "test_plan": ["Run pytest tests/test_service.py"],
                        "confidence": "high",
                    }
                )
                + "\n```"
            ]
        )
        fix_svc = FixService(
            retrieval_service=retrieval, llm=fix_llm, storage=storage, settings=tmp_settings
        )
        fix_res = fix_svc.diagnose(
            db,
            FixRequestParams(
                error_input="FAILED tests/test_service.py - AssertionError: False is not True",
                request_id="req-v12-fix-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )
        assert fix_res.status == "diagnosed"
        assert fix_res.patch_valid is True
        assert fix_res.proposed_diff is not None and "@@ -7,2 +7,2 @@" in fix_res.proposed_diff
        fix_msgs, fix_json_mode = fix_llm.calls[0]
        assert fix_json_mode is True
        assert "N: " in fix_msgs[0].content
        assert "7: def fetch_status" in fix_msgs[1].content
        assert "File Views (1-indexed line numbers):" in fix_msgs[1].content

        # 2. /pr reconstructs overlapping chunks accurately and approves/executes PR
        pr_llm = _RecordingLLM(
            [
                json.dumps(
                    {
                        "unified_diff": true_line_diff,
                        "commit_message": "fix: return ok=True from fetch_status",
                        "pr_title": "fix: return ok=True from fetch_status",
                        "pr_body": "Fixes status return value.",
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
                            "number": 21,
                            "html_url": "https://github.com/debkrm/v12-pr2-demo/pull/21",
                        },
                    )
                )
            ),
        )
        pr_svc = PrService(
            retrieval_service=retrieval,
            llm=pr_llm,
            storage=storage,
            github_client=gh,
            settings=tmp_settings,
        )
        pr_prop = pr_svc.propose_change(
            db,
            PrProposeParams(
                task="Fix fetch_status to return ok=True",
                request_id="req-v12-pr-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                branch_name="main",
                working_branch="difflore/fix-status",
                test_command="pytest -q",
                user_id=user.id,
            ),
        )
        assert pr_prop.status == "awaiting_approval"
        assert "@@ -7,2 +7,2 @@" in pr_prop.proposed_diff
        pr_msgs, pr_json_mode = pr_llm.calls[0]
        assert pr_json_mode is True
        assert "N: " in pr_msgs[0].content
        assert "7: def fetch_status" in pr_msgs[1].content

        pr_exec = pr_svc.approve_and_execute(
            db,
            PrApproveParams(
                proposal_id=pr_prop.proposal_id,
                approved=True,
                request_id="req-v12-pr-exec",
                clone_url=str(bare_dir),
                push_branch=False,
                user_id=user.id,
            ),
        )
        assert pr_exec.status == "pr_created"
        assert pr_exec.test_before_passed is False
        assert pr_exec.test_after_passed is True
        assert pr_exec.pr_number == 21

        # 3. /docs includes numbered Target Documentation File and validates unified_diff
        docs_llm = _RecordingLLM(
            [
                json.dumps(
                    {
                        "unified_diff": docs_line_diff,
                        "summary": "Document fetch_status with line citation",
                    }
                )
            ]
        )
        docs_svc = DocsService(
            retrieval_service=retrieval, llm=docs_llm, storage=storage, settings=tmp_settings
        )
        docs_prop = docs_svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                instructions="Document fetch_status in README.md",
                request_id="req-v12-docs-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
            ),
        )
        assert docs_prop.status == "awaiting_approval"
        assert docs_prop.touched_files == ["README.md"]
        assert "src/service.py#L7-L8" in docs_prop.proposed_diff
        docs_msgs, docs_json_mode = docs_llm.calls[0]
        assert docs_json_mode is True
        assert "Target Documentation File (README.md):" in docs_msgs[1].content
        assert "5: ## Endpoints" in docs_msgs[1].content

        # Ensure approval record exists for docs proposal and was not auto-executed
        approval_row = db.get(ActionApproval, docs_prop.approval_id)
        assert approval_row is not None
        assert approval_row.status == "pending"
