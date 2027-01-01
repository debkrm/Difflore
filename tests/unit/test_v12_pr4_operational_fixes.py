"""Regression tests for production operational fixes discovered during v1.2 PR 4."""

from __future__ import annotations

import io
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter
from difflore.core.config import Settings
from difflore.core.errors import ValidationError
from difflore.core.redis_client import CacheStore
from difflore.db.models import Branch, CodeChunk, Repository, User, Workspace
from difflore.docs.service import DocsProposeParams, DocsService
from difflore.mcp import server as mcp_server_mod
from difflore.pr.github import GitHubClient
from difflore.pr.service import (
    PrApproveParams,
    PrProposeParams,
    PrService,
    build_pr_action_list,
    validate_proposal_test_command,
)
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.local import LocalArtifactStorage
from difflore.tools.mutating import validate_test_command
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


def test_validate_proposal_test_command_allows_none_without_weakening_tool_allowlist() -> None:
    assert validate_proposal_test_command("none") == "none"
    assert validate_proposal_test_command(" NONE ") == "none"
    assert validate_proposal_test_command("pytest -q") == "pytest -q"

    with pytest.raises(ValidationError):
        validate_proposal_test_command("rm -rf /")
    with pytest.raises(ValidationError):
        validate_test_command("none")

    actions_none = build_pr_action_list(
        working_branch="difflore/docs-fix",
        base_branch="main",
        touched_files=["README.md"],
        test_command="none",
        commit_message="docs: update README",
    )
    assert actions_none == [
        "create_branch(difflore/docs-fix)",
        "apply_patch(README.md)",
        "git_commit(docs: update README)",
        "open_pull_request(difflore/docs-fix -> main)",
    ]


def test_pr_service_skips_tests_when_test_command_is_none(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    import subprocess

    bare_dir = tmp_path / "origin.git"
    work_dir = tmp_path / "work"
    subprocess.run(["git", "init", "--bare", str(bare_dir)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(bare_dir), str(work_dir)], check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-b", "main"], cwd=work_dir, check=True, capture_output=True)
    (work_dir / "README.md").write_text("# Demo\n\nInitial text.\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=work_dir, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "init",
        ],
        cwd=work_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "main"], cwd=work_dir, check=True, capture_output=True
    )
    head_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=work_dir, check=True, capture_output=True, text=True
    ).stdout.strip()

    tmp_settings.ingestion_allow_local_clone = True
    tmp_settings.embedding_provider = "hash"

    with db_session_factory() as db:
        user = User(external_id="u:pr4", username="pr4")
        db.add(user)
        db.flush()
        ws = Workspace(name="PR4", slug="pr4", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="acme",
            name="demo",
            full_name="acme/demo",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main", head_commit_sha=head_sha)
        db.add(branch)
        db.flush()
        chunk = CodeChunk(
            id=uuid.uuid4(),
            indexed_file_id=uuid.uuid4(),
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha=head_sha,
            file_path="README.md",
            chunk_index=0,
            symbol_name="Demo",
            symbol_type="section",
            language="markdown",
            start_line=1,
            end_line=3,
            content="# Demo\n\nInitial text.",
            content_sha256="deadbeef",
            imports_json=[],
            related_symbols_json=[],
            metadata_json={},
        )
        db.add(chunk)
        db.commit()

        embedder = HashEmbeddingAdapter(dimension=64)
        store = QdrantChunkStore(
            QdrantClient(":memory:"),
            collection_name="test_pr4_none_tests",
            embedding_dimension=64,
        )
        store.upsert_chunks(
            [chunk],
            embedder.embed_documents([chunk.content]),
            repo_full_name=repo.full_name,
            branch_names={str(branch.id): "main"},
        )
        retrieval = RetrievalService(
            store=store,
            embedder=embedder,
            cache=CacheStore(FakeRedis()),
            settings=tmp_settings,
        )
        diff = (
            "--- a/README.md\n"
            "+++ b/README.md\n"
            "@@ -1,3 +1,3 @@\n"
            " # Demo\n"
            " \n"
            "-Initial text.\n"
            "+Updated text.\n"
        )
        llm = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "unified_diff": diff,
                        "commit_message": "docs: update README",
                        "pr_title": "docs: update README",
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
                            "number": 12,
                            "html_url": "https://github.com/acme/demo/pull/12",
                            "state": "open",
                            "title": "docs: update README",
                        },
                    )
                )
            ),
        )
        svc = PrService(
            retrieval_service=retrieval,
            llm=llm,
            storage=LocalArtifactStorage(tmp_path / "artifacts"),
            github_client=gh,
            settings=tmp_settings,
        )
        prop = svc.propose_change(
            db,
            PrProposeParams(
                task="Update README text",
                request_id="req-pr4-none",
                workspace_id=ws.id,
                repository_id=repo.id,
                branch_name="main",
                working_branch="difflore/update-readme",
                test_command="none",
                user_id=user.id,
            ),
        )
        assert prop.action_bundle["test_command"] == "none"

        res = svc.approve_and_execute(
            db,
            PrApproveParams(
                proposal_id=prop.proposal_id,
                approved=True,
                request_id="req-pr4-none-exec",
                clone_url=str(bare_dir),
                push_branch=True,
                user_id=user.id,
            ),
        )
        assert res.status == "pr_created"
        assert res.test_before_passed is None
        assert res.test_after_passed is None
        assert res.pr_number == 12


def test_run_stdio_server_wires_retrieval_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.embedding_provider = "hash"
    tmp_settings.mcp_auth_tokens = None

    class _FakeQdrantClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    captured: dict[str, Any] = {}

    class _FakeMcpServer:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

        def handle_request(self, raw: dict[str, Any], *, bearer_token: str | None = None) -> Any:
            return mcp_server_mod.JsonRpcResponse(id=raw.get("id"), result={"ok": True})

    monkeypatch.setattr(mcp_server_mod, "get_settings", lambda: tmp_settings)
    monkeypatch.setattr(mcp_server_mod, "QdrantClient", _FakeQdrantClient)
    monkeypatch.setattr(mcp_server_mod, "get_session_factory", lambda: db_session_factory)
    monkeypatch.setattr(mcp_server_mod, "DiffloreMcpServer", _FakeMcpServer)
    monkeypatch.setattr(
        mcp_server_mod,
        "get_redis_client",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("redis offline")),
    )

    stdin = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
    stdout = io.StringIO()
    rc = mcp_server_mod.run_stdio_server(token="tok", stdin=stdin, stdout=stdout)
    assert rc == 0
    assert isinstance(captured["retrieval_service"], RetrievalService)
    assert json.loads(stdout.getvalue().strip())["result"] == {"ok": True}


def test_docs_service_propose_docs_accepts_test_command_none(
    tmp_path: Path,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.embedding_provider = "hash"
    with db_session_factory() as db:
        user = User(external_id="u:docs-pr4", username="docs_pr4")
        db.add(user)
        db.flush()
        ws = Workspace(name="DocsPR4", slug="docs-pr4", owner_user_id=user.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="acme",
            name="demo",
            full_name="acme/demo",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main", head_commit_sha="deadbeef")
        db.add(branch)
        db.flush()
        chunk = CodeChunk(
            id=uuid.uuid4(),
            indexed_file_id=uuid.uuid4(),
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="deadbeef",
            file_path="README.md",
            chunk_index=0,
            symbol_name="Demo",
            symbol_type="section",
            language="markdown",
            start_line=1,
            end_line=3,
            content="# Demo\n\nInitial docs.",
            content_sha256="deadbeef",
            imports_json=[],
            related_symbols_json=[],
            metadata_json={},
        )
        src_chunk = CodeChunk(
            id=uuid.uuid4(),
            indexed_file_id=uuid.uuid4(),
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="deadbeef",
            file_path="src/app.py",
            chunk_index=0,
            symbol_name="health",
            symbol_type="function",
            language="python",
            start_line=1,
            end_line=2,
            content="def health() -> str:\n    return 'ok'",
            content_sha256="cafebabe",
            imports_json=[],
            related_symbols_json=[],
            metadata_json={},
        )
        db.add_all([chunk, src_chunk])
        db.commit()

        embedder = HashEmbeddingAdapter(dimension=64)
        store = QdrantChunkStore(
            QdrantClient(":memory:"),
            collection_name="test_docs_none",
            embedding_dimension=64,
        )
        store.upsert_chunks(
            [chunk, src_chunk],
            embedder.embed_documents([chunk.content, src_chunk.content]),
            repo_full_name=repo.full_name,
            branch_names={str(branch.id): "main"},
        )
        retrieval = RetrievalService(
            store=store,
            embedder=embedder,
            cache=CacheStore(FakeRedis()),
            settings=tmp_settings,
        )
        diff = (
            "--- a/README.md\n"
            "+++ b/README.md\n"
            "@@ -1,3 +1,3 @@\n"
            " # Demo\n"
            " \n"
            "-Initial docs.\n"
            "+Updated docs (`src/app.py`).\n"
        )
        llm = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "summary": "Updated README docs",
                        "unified_diff": diff,
                        "commit_message": "docs: update README",
                        "pr_title": "docs: update README",
                    }
                )
            ]
        )
        svc = DocsService(
            retrieval_service=retrieval,
            llm=llm,
            storage=LocalArtifactStorage(tmp_path / "artifacts"),
            settings=tmp_settings,
        )
        res = svc.propose_docs(
            db,
            DocsProposeParams(
                target="README.md",
                instructions="Update README docs",
                request_id="req-docs-none",
                workspace_id=ws.id,
                repository_id=repo.id,
                branch_name="main",
                working_branch="difflore/docs-none",
                test_command="none",
                user_id=user.id,
            ),
        )
        assert res.status == "awaiting_approval"
        assert res.action_bundle["test_command"] == "none"
        assert not any(a.startswith("run_tests(") for a in res.action_bundle["actions"])
        assert "apply_patch(README.md)" in res.action_bundle["actions"]
