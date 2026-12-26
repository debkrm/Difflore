"""Integration tests for M05 test-selection tools and FixService proposal mode."""

from __future__ import annotations

import json

import pytest
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.llm import DeterministicLLMAdapter
from difflore.core.config import Settings
from difflore.core.redis_client import CacheStore
from difflore.db.models import (
    Branch,
    CodeChunk,
    IndexedFile,
    IndexingJob,
    Repository,
    User,
    Workspace,
)
from difflore.fix.service import FixRequestParams, FixService
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.local import LocalArtifactStorage
from difflore.tools.base import ToolExecutionContext
from difflore.tools.fix_tools import build_fix_tool_registry
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration


def _seed_repo(
    db: Session,
    retrieval: RetrievalService,
    tmp_settings: Settings,
) -> tuple[Workspace, User, Repository, Branch]:
    owner = User(external_id="discord:fixuser", username="fixuser")
    db.add(owner)
    db.flush()
    ws = Workspace(name="FixWS", slug="fix-ws", owner_user_id=owner.id)
    db.add(ws)
    db.flush()
    repo = Repository(
        workspace_id=ws.id,
        provider="github",
        owner="debkrm",
        name="calc",
        full_name="debkrm/calc",
        default_branch="main",
    )
    db.add(repo)
    db.flush()
    branch = Branch(repository_id=repo.id, name="main", head_commit_sha="feedface12345678")
    db.add(branch)
    db.flush()

    src_file = IndexedFile(
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedface12345678",
        file_path="src/calc.py",
        content_sha256="a" * 64,
        language="python",
        size_bytes=50,
        line_count=2,
    )
    test_file = IndexedFile(
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedface12345678",
        file_path="tests/test_calc.py",
        content_sha256="b" * 64,
        language="python",
        size_bytes=50,
        line_count=2,
    )
    db.add_all([src_file, test_file])
    db.flush()

    src_chunk = CodeChunk(
        indexed_file_id=src_file.id,
        repository_id=repo.id,
        branch_id=branch.id,
        commit_sha="feedface12345678",
        file_path="src/calc.py",
        chunk_index=0,
        symbol_name="add_numbers",
        symbol_type="function",
        language="python",
        start_line=1,
        end_line=2,
        content="def add_numbers(a: int, b: int) -> int:\n    return a - b\n",
        content_sha256="c" * 64,
    )
    db.add(src_chunk)
    db.commit()

    retrieval.sync_repository_chunks(db, repo.id, branch_id=branch.id)
    return ws, owner, repo, branch


def test_fix_tools_discover_select_and_get_logs(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    qdrant_mem = QdrantClient(":memory:")
    retrieval = RetrievalService(
        store=QdrantChunkStore(
            qdrant_mem, collection_name="test_fix_tools", embedding_dimension=64
        ),
        embedder=HashEmbeddingAdapter(dimension=64),
        cache=CacheStore(FakeRedis()),
        settings=tmp_settings,
    )
    storage = LocalArtifactStorage(tmp_settings.artifact_storage_path)
    saved_ref = storage.write_bytes("logs/test_run.log", b"FAILED test_calc.py\nTOKEN=secret123456")

    with db_session_factory() as db:
        ws, owner, repo, branch = _seed_repo(db, retrieval, tmp_settings)
        job = IndexingJob(
            workspace_id=ws.id,
            repository_id=repo.id,
            branch_id=branch.id,
            job_type="repo_index",
            status="succeeded",
            artifact_ref=saved_ref,
        )
        db.add(job)
        db.commit()

        registry = build_fix_tool_registry()
        ctx = ToolExecutionContext(
            request_id="req-fix-tools",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name=branch.name,
            branch_id=branch.id,
            user_id=owner.id,
            db=db,
            repo_dir=None,
            settings=tmp_settings,
        )

        disc = registry.execute("discover_tests", {}, ctx)
        assert disc.ok is True
        assert "tests/test_calc.py" in disc.output

        sel = registry.execute(
            "select_tests",
            {"candidate_files": ["src/calc.py"], "candidate_symbols": ["add_numbers"]},
            ctx,
        )
        assert sel.ok is True
        assert sel.metadata["selected"] == ["tests/test_calc.py"]
        assert "pytest tests/test_calc.py" in str(sel.metadata["recommended_command"])

        logs = registry.execute("get_test_logs", {"artifact_ref": saved_ref}, ctx)
        assert logs.ok is True
        assert "FAILED test_calc.py" in logs.output
        assert "secret123456" not in logs.output

        # Must fail closed when db is unavailable for ownership check
        no_db_ctx = ToolExecutionContext(
            request_id="req-fix-nodb",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name=branch.name,
            branch_id=branch.id,
            user_id=owner.id,
            db=None,
            repo_dir=None,
            settings=tmp_settings,
        )
        no_db_logs = registry.execute("get_test_logs", {"artifact_ref": saved_ref}, no_db_ctx)
        assert no_db_logs.ok is False
        assert no_db_logs.error_code == "service_unavailable"


def test_fix_service_proposal_validation_and_abstention(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    qdrant_mem = QdrantClient(":memory:")
    retrieval = RetrievalService(
        store=QdrantChunkStore(qdrant_mem, collection_name="test_fix_svc", embedding_dimension=64),
        embedder=HashEmbeddingAdapter(dimension=64),
        cache=CacheStore(FakeRedis()),
        settings=tmp_settings,
    )
    storage = LocalArtifactStorage(tmp_settings.artifact_storage_path)

    valid_diff = (
        "--- a/src/calc.py\n"
        "+++ b/src/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add_numbers(a: int, b: int) -> int:\n"
        "-    return a - b\n"
        "+    return a + b\n"
    )
    invalid_diff = (
        "--- a/src/calc.py\n"
        "+++ b/src/calc.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def add_numbers(a: int, b: int) -> int:\n"
        "-    return WRONG_LINE\n"
        "+    return a + b\n"
    )

    with db_session_factory() as db:
        ws, owner, repo, _branch = _seed_repo(db, retrieval, tmp_settings)

        # 1. Valid proposal saved as artifact
        llm_valid = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "root_cause": "add_numbers subtracts b instead of adding b.",
                        "unified_diff": valid_diff,
                        "test_plan": ["Run pytest tests/test_calc.py"],
                        "confidence": "high",
                    }
                )
            ]
        )
        svc = FixService(
            retrieval_service=retrieval, llm=llm_valid, storage=storage, settings=tmp_settings
        )
        res = svc.diagnose(
            db,
            FixRequestParams(
                error_input="FAILED tests/test_calc.py - AssertionError: add_numbers(2, 3) == -1",
                request_id="req-fix-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
        )
        assert res.status == "diagnosed"
        assert res.bug_category == "assertion_test_failure"
        assert res.patch_valid is True
        assert res.proposed_diff == valid_diff
        assert res.artifact_ref == "fix/req-fix-1.diff"
        assert storage.read_bytes("fix/req-fix-1.diff").decode("utf-8") == valid_diff

        # 2. Invalid patch discarded, root cause still returned
        llm_invalid = DeterministicLLMAdapter(
            scripted_responses=[
                json.dumps(
                    {
                        "root_cause": "add_numbers has wrong operator.",
                        "unified_diff": invalid_diff,
                        "test_plan": ["Run pytest tests/test_calc.py"],
                        "confidence": "medium",
                    }
                )
            ]
        )
        svc_bad = FixService(
            retrieval_service=retrieval, llm=llm_invalid, storage=storage, settings=tmp_settings
        )
        res_bad = svc_bad.diagnose(
            db,
            FixRequestParams(
                error_input="AssertionError: add_numbers failed",
                request_id="req-fix-2",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
        )
        assert res_bad.status == "diagnosed"
        assert res_bad.patch_valid is False
        assert res_bad.proposed_diff is None
        assert len(res_bad.patch_validation_errors) >= 1

        # 3. Unknown/low-confidence log on an INDEXED repo must abstain instead of proposing diff
        res_unknown_indexed = svc.diagnose(
            db,
            FixRequestParams(
                error_input="Something went wrong during processing. Please check logs.",
                request_id="req-fix-unknown-indexed",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
        )
        assert res_unknown_indexed.status == "insufficient_evidence"
        assert res_unknown_indexed.bug_category_label == "unknown/needs investigation"
        assert res_unknown_indexed.proposed_diff is None
        assert len(res_unknown_indexed.missing_evidence) >= 1

        # 4. Insufficient evidence abstention on empty repo
        empty_repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="debkrm",
            name="empty",
            full_name="debkrm/empty",
            default_branch="main",
        )
        db.add(empty_repo)
        db.flush()
        db.add(Branch(repository_id=empty_repo.id, name="main", head_commit_sha="00001111"))
        db.commit()

        res_insuff = svc.diagnose(
            db,
            FixRequestParams(
                error_input="Something failed unexpectedly.",
                request_id="req-fix-3",
                workspace_id=ws.id,
                repository_id=empty_repo.id,
                user_id=owner.id,
            ),
        )
        assert res_insuff.status == "insufficient_evidence"
        assert res_insuff.bug_category_label == "unknown/needs investigation"
        assert res_insuff.proposed_diff is None
        assert len(res_insuff.missing_evidence) >= 1
