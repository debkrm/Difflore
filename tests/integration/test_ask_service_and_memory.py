"""Integration tests for AskService, scoped conversation memory, and ToolExecution telemetry."""

from __future__ import annotations

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from difflore.agent.ask_service import AskRequestParams, AskService
from difflore.agent.llm import DeterministicLLMAdapter
from difflore.core.config import Settings
from difflore.core.errors import NotFoundError
from difflore.core.redis_client import CacheStore
from difflore.db.models import (
    Branch,
    CodeChunk,
    IndexedFile,
    Message,
    Repository,
    ToolExecution,
    User,
    Workspace,
)
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration


def test_ask_service_persists_memory_and_enforces_scope(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    qdrant_mem = QdrantClient(":memory:")
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(qdrant_mem, collection_name="test_ask_int", embedding_dimension=64)
    retrieval = RetrievalService(
        store=store,
        embedder=embedder,
        cache=CacheStore(FakeRedis()),
        settings=tmp_settings,
    )

    with db_session_factory() as db:
        owner = User(external_id="discord:owner1", username="owner1")
        other_user = User(external_id="discord:other", username="other")
        db.add_all([owner, other_user])
        db.flush()

        ws = Workspace(name="MainWS", slug="main-ws", owner_user_id=owner.id)
        db.add(ws)
        db.flush()

        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="debkrm",
            name="core",
            full_name="debkrm/core",
            default_branch="main",
        )
        db.add(repo)
        db.flush()

        branch = Branch(repository_id=repo.id, name="main", head_commit_sha="deadbeef12345678")
        db.add(branch)
        db.flush()

        indexed = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="deadbeef12345678",
            file_path="src/auth.py",
            content_sha256="a" * 64,
            language="python",
            size_bytes=80,
            line_count=3,
        )
        db.add(indexed)
        db.flush()

        chunk = CodeChunk(
            indexed_file_id=indexed.id,
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="deadbeef12345678",
            file_path="src/auth.py",
            chunk_index=0,
            symbol_name="verify_jwt",
            symbol_type="function",
            language="python",
            start_line=1,
            end_line=3,
            content="def verify_jwt(token: str) -> bool:\n    return bool(token)\n",
            content_sha256="b" * 64,
        )
        db.add(chunk)
        db.commit()

        synced = retrieval.sync_repository_chunks(db, repo.id, branch_id=branch.id)
        assert synced == 1

        service = AskService(
            retrieval_service=retrieval,
            llm=DeterministicLLMAdapter(),
            settings=tmp_settings,
        )

        # Turn 1
        res1 = service.ask(
            db,
            AskRequestParams(
                question="How does verify_jwt work?",
                request_id="req-int-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
        )
        assert res1.state.status == "completed"
        assert "src/auth.py" in (res1.state.final_response or "")
        assert any(c.file_path == "src/auth.py" for c in res1.state.retrieved_context)

        # Verify ToolExecution telemetry persisted
        execs = list(
            db.scalars(select(ToolExecution).where(ToolExecution.request_id == "req-int-1")).all()
        )
        assert len(execs) >= 1
        assert execs[0].action_class == "read_only"

        # Turn 2 reusing conversation_id
        res2 = service.ask(
            db,
            AskRequestParams(
                question="What parameters does it take?",
                request_id="req-int-2",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
                conversation_id=res1.conversation_id,
            ),
        )
        assert res2.conversation_id == res1.conversation_id
        msgs = list(
            db.scalars(select(Message).where(Message.conversation_id == res1.conversation_id)).all()
        )
        assert len(msgs) == 4  # 2 user + 2 assistant

        # Cross-user access to the same conversation_id must fail
        with pytest.raises(NotFoundError):
            service.ask(
                db,
                AskRequestParams(
                    question="Leak check",
                    request_id="req-int-3",
                    workspace_id=ws.id,
                    repository_id=repo.id,
                    user_id=other_user.id,
                    conversation_id=res1.conversation_id,
                ),
            )

        # Unindexed branch must fail with actionable NotFoundError
        with pytest.raises(NotFoundError):
            service.ask(
                db,
                AskRequestParams(
                    question="Check missing branch",
                    request_id="req-int-4",
                    workspace_id=ws.id,
                    repository_id=repo.id,
                    branch_name="nonexistent-branch",
                    user_id=owner.id,
                ),
            )


def test_readonly_tools_db_fallback_without_repo_dir(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    from difflore.tools.base import ToolExecutionContext
    from difflore.tools.registry import build_readonly_tool_registry

    with db_session_factory() as db:
        owner = User(external_id="discord:fallback", username="fallback")
        db.add(owner)
        db.flush()
        ws = Workspace(name="FallbackWS", slug="fallback-ws", owner_user_id=owner.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="debkrm",
            name="fb",
            full_name="debkrm/fb",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main", head_commit_sha="cafebabe12345678")
        db.add(branch)
        db.flush()
        indexed = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="cafebabe12345678",
            file_path="src/mod.py",
            content_sha256="c" * 64,
            language="python",
            size_bytes=40,
            line_count=2,
        )
        db.add(indexed)
        db.flush()
        chunk = CodeChunk(
            indexed_file_id=indexed.id,
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="cafebabe12345678",
            file_path="src/mod.py",
            chunk_index=0,
            symbol_name="hello",
            symbol_type="function",
            language="python",
            start_line=1,
            end_line=2,
            content="def hello() -> str:\n    return 'world'\n",
            content_sha256="d" * 64,
        )
        db.add(chunk)
        db.commit()

        registry = build_readonly_tool_registry()
        ctx = ToolExecutionContext(
            request_id="req-fb-1",
            workspace_id=ws.id,
            repository_id=repo.id,
            repo_full_name="debkrm/fb",
            branch_name="main",
            branch_id=branch.id,
            commit_sha="cafebabe12345678",
            db=db,
            repo_dir=None,
            settings=tmp_settings,
        )

        listed = registry.execute("list_repository", {}, ctx)
        assert listed.ok is True
        assert "src/mod.py" in listed.output

        read_res = registry.execute(
            "read_file", {"file_path": "src/mod.py", "start_line": 1, "end_line": 2}, ctx
        )
        assert read_res.ok is True
        assert "def hello()" in read_res.output
        assert len(read_res.citations) == 1

        hist_res = registry.execute("get_git_history", {"branch": "main"}, ctx)
        assert hist_res.ok is True
        assert "cafebabe12345678" in hist_res.output


def test_ask_service_cancellation_preserves_conversation_and_telemetry(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    import json
    import threading

    from difflore.db.models import Conversation

    tmp_settings.embedding_provider = "hash"
    tmp_settings.embedding_dimension = 64

    qdrant_mem = QdrantClient(":memory:")
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(qdrant_mem, collection_name="test_ask_cancel", embedding_dimension=64)
    retrieval = RetrievalService(
        store=store,
        embedder=embedder,
        cache=CacheStore(FakeRedis()),
        settings=tmp_settings,
    )

    with db_session_factory() as db:
        owner = User(external_id="discord:cancel", username="cancel_user")
        db.add(owner)
        db.flush()
        ws = Workspace(name="CancelWS", slug="cancel-ws", owner_user_id=owner.id)
        db.add(ws)
        db.flush()
        repo = Repository(
            workspace_id=ws.id,
            provider="github",
            owner="debkrm",
            name="cancelrepo",
            full_name="debkrm/cancelrepo",
            default_branch="main",
        )
        db.add(repo)
        db.flush()
        branch = Branch(repository_id=repo.id, name="main", head_commit_sha="deadbeef00001111")
        db.add(branch)
        db.commit()

        # 1. Pre-set cancellation
        cancel_ev = threading.Event()
        cancel_ev.set()
        service = AskService(
            retrieval_service=retrieval,
            llm=DeterministicLLMAdapter(),
            settings=tmp_settings,
        )
        res1 = service.ask(
            db,
            AskRequestParams(
                question="Cancelled before step 1",
                request_id="req-cancel-1",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
            cancel_event=cancel_ev,
        )
        assert res1.state.status == "cancelled"

        # 2. Cancellation after 1 tool call
        cancel_after_tool = threading.Event()

        class _CancelAfterToolLLM(DeterministicLLMAdapter):
            def __init__(self) -> None:
                super().__init__()
                self._step = 0

            def generate(self, messages, *, max_tokens=1024, temperature=0.1):
                self._step += 1
                if self._step == 1:
                    return super().generate(
                        messages, max_tokens=max_tokens, temperature=temperature
                    )
                cancel_after_tool.set()
                return super().generate(messages, max_tokens=max_tokens, temperature=temperature)

        service2 = AskService(
            retrieval_service=retrieval,
            llm=_CancelAfterToolLLM(),
            settings=tmp_settings,
        )
        res2 = service2.ask(
            db,
            AskRequestParams(
                question="Cancelled after tool call",
                request_id="req-cancel-2",
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=owner.id,
            ),
            cancel_event=cancel_after_tool,
        )
        assert res2.state.status == "cancelled"

    with db_session_factory() as verify_db:
        assert verify_db.get(Conversation, res1.conversation_id) is not None
        assert (
            len(
                list(
                    verify_db.scalars(
                        select(Message).where(Message.conversation_id == res1.conversation_id)
                    ).all()
                )
            )
            == 0
        )
        assert verify_db.get(Conversation, res2.conversation_id) is not None
        execs = list(
            verify_db.scalars(
                select(ToolExecution).where(ToolExecution.request_id == "req-cancel-2")
            ).all()
        )
        assert len(execs) == 1
        assert json.loads(json.dumps({"ok": True}))["ok"] is True


def test_db_backed_tool_timeout_does_not_race_caller_session(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
) -> None:
    import time
    import uuid

    from pydantic import BaseModel

    from difflore.db.models import ActionClass
    from difflore.tools.base import ToolExecutionContext, ToolResult, ToolSpec
    from difflore.tools.registry import ReadOnlyToolRegistry

    class _Args(BaseModel):
        pass

    def _slow_db_tool(_args: _Args, ctx: ToolExecutionContext) -> ToolResult:
        assert ctx.db is not None
        _ = ctx.db.scalar(select(User).limit(1))
        time.sleep(0.5)
        return ToolResult(tool_name="slow_db", ok=True, output="done")

    tmp_settings.agent_tool_timeout_seconds = 0.1
    registry = ReadOnlyToolRegistry(default_timeout=0.1)
    registry.register(
        ToolSpec(
            name="slow_db",
            description="slow db",
            action_class=ActionClass.READ_ONLY,
            input_model=_Args,
            timeout_seconds=0.1,
            max_output_bytes=1024,
        ),
        _slow_db_tool,
    )

    with db_session_factory() as db:
        ctx = ToolExecutionContext(
            request_id="req-slow-db-1",
            workspace_id=uuid.uuid4(),
            repository_id=uuid.uuid4(),
            repo_full_name="debkrm/test",
            branch_name="main",
            db=db,
            settings=tmp_settings,
        )
        t0 = time.monotonic()
        res = registry.execute("slow_db", {}, ctx)
        elapsed = time.monotonic() - t0
        db.commit()

        assert res.ok is False
        assert res.error_code == "tool_timeout"
        assert elapsed < 0.4
        exec_row = db.scalar(
            select(ToolExecution).where(ToolExecution.request_id == "req-slow-db-1")
        )
        assert exec_row is not None
        assert exec_row.status == "failed"
