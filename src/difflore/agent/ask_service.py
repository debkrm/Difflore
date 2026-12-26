"""Service coordinating scoped /ask execution, memory, and tool telemetry."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.agent.llm import LLMAdapter, create_llm_adapter
from difflore.agent.memory import ConversationMemoryStore
from difflore.agent.orchestrator import (
    AgentState,
    AgentStreamEvent,
    ReadOnlyAgentOrchestrator,
)
from difflore.core.config import Settings, get_settings
from difflore.core.errors import NotFoundError, ValidationError
from difflore.db.models import Branch, Repository, User, Workspace
from difflore.rag.retrieval import RetrievalService
from difflore.tools.base import ToolExecutionContext
from difflore.tools.registry import ReadOnlyToolRegistry, build_readonly_tool_registry


@dataclass(frozen=True)
class AskRequestParams:
    """Normalized parameters for an /ask execution."""

    question: str
    request_id: str
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    repository_full_name: str | None = None
    branch_name: str | None = None
    path_filter: str | None = None
    user_id: uuid.UUID | None = None
    user_external_id: str | None = None
    conversation_id: uuid.UUID | None = None
    channel_id: str | None = None
    repo_dir: Path | None = None


@dataclass(frozen=True)
class AskExecutionResult:
    """Complete result of an /ask execution with persisted conversation metadata."""

    state: AgentState
    conversation_id: uuid.UUID
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repo_full_name: str
    branch_name: str
    commit_sha: str | None


class AskService:
    """Runs read-only /ask agent workflows with scoped memory and tool telemetry."""

    def __init__(
        self,
        *,
        retrieval_service: RetrievalService,
        llm: LLMAdapter | None = None,
        registry: ReadOnlyToolRegistry | None = None,
        memory: ConversationMemoryStore | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._retrieval = retrieval_service
        self._llm = llm or create_llm_adapter(self._settings)
        self._registry = registry or build_readonly_tool_registry(
            max_output_bytes=self._settings.agent_tool_max_output_bytes,
            default_timeout=self._settings.agent_tool_timeout_seconds,
        )
        self._memory = memory or ConversationMemoryStore()

    def ask(
        self,
        db: Session,
        params: AskRequestParams,
        *,
        cancel_event: threading.Event | None = None,
        on_event: Callable[[AgentStreamEvent], None] | None = None,
    ) -> AskExecutionResult:
        """Execute a read-only /ask turn and persist conversation history."""
        workspace = self._resolve_workspace(db, params.workspace_id)
        user = self._resolve_user(
            db,
            user_id=params.user_id,
            external_id=params.user_external_id,
        )
        repo = self._resolve_repository(
            db,
            workspace_id=workspace.id,
            repository_id=params.repository_id,
            full_name=params.repository_full_name,
        )
        branch_name = (params.branch_name or repo.default_branch).strip()
        branch = db.scalar(
            select(Branch).where(Branch.repository_id == repo.id, Branch.name == branch_name)
        )
        if branch is None:
            raise NotFoundError(
                f"Branch '{branch_name}' is not indexed for '{repo.full_name}'. Index it first.",
                details={"repository": repo.full_name, "branch": branch_name},
            )

        conversation = self._memory.get_or_create_conversation(
            db,
            workspace_id=workspace.id,
            repository_id=repo.id,
            user_id=user.id,
            conversation_id=params.conversation_id,
            channel_id=params.channel_id,
            title=params.question[:120],
        )
        history = self._memory.load_recent_messages(
            db,
            conversation.id,
            limit=self._settings.agent_memory_max_messages,
        )

        effective_question = params.question.strip()
        if params.path_filter:
            effective_question = (
                f"{effective_question}\n[Scope hint: focus on path prefix '{params.path_filter}']"
            )

        ctx = ToolExecutionContext(
            request_id=params.request_id,
            workspace_id=workspace.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name=branch.name,
            branch_id=branch.id,
            commit_sha=branch.head_commit_sha,
            user_id=user.id,
            conversation_id=conversation.id,
            db=db,
            retrieval_service=self._retrieval,
            repo_dir=params.repo_dir,
            settings=self._settings,
        )

        orchestrator = ReadOnlyAgentOrchestrator(
            llm=self._llm,
            registry=self._registry,
            max_steps=self._settings.agent_max_steps,
            token_budget=self._settings.agent_token_budget,
        )
        state = orchestrator.run(
            effective_question,
            ctx,
            history=history,
            cancel_event=cancel_event,
            on_event=on_event,
        )

        if state.status != "cancelled":
            self._memory.append_turn(
                db,
                conversation_id=conversation.id,
                user_content=params.question.strip(),
                assistant_content=state.final_response or "",
                assistant_metadata={
                    "request_id": params.request_id,
                    "status": state.status,
                    "confidence": state.confidence,
                    "commit_sha": branch.head_commit_sha,
                    "steps_used": state.steps_used,
                    "tokens_used": state.tokens_used,
                    "citations": [
                        {
                            "file_path": c.file_path,
                            "start_line": c.start_line,
                            "end_line": c.end_line,
                            "commit_sha": c.commit_sha,
                        }
                        for c in state.retrieved_context
                    ],
                },
            )
        db.commit()

        return AskExecutionResult(
            state=state,
            conversation_id=conversation.id,
            workspace_id=workspace.id,
            repository_id=repo.id,
            repo_full_name=repo.full_name,
            branch_name=branch.name,
            commit_sha=branch.head_commit_sha,
        )

    @staticmethod
    def _resolve_workspace(db: Session, workspace_id: uuid.UUID | None) -> Workspace:
        if workspace_id is not None:
            ws = db.get(Workspace, workspace_id)
            if ws is None:
                raise NotFoundError(
                    "Workspace not found", details={"workspace_id": str(workspace_id)}
                )
            return ws

        ws = db.scalar(select(Workspace).where(Workspace.slug == "default"))
        if ws is not None:
            return ws

        owner = db.scalar(select(User).where(User.external_id == "system:default"))
        if owner is None:
            owner = User(external_id="system:default", username="system", display_name="System")
            db.add(owner)
            db.flush()
        ws = Workspace(name="Default Workspace", slug="default", owner_user_id=owner.id)
        db.add(ws)
        db.flush()
        return ws

    @staticmethod
    def _resolve_user(
        db: Session,
        *,
        user_id: uuid.UUID | None,
        external_id: str | None,
    ) -> User:
        if user_id is not None:
            user = db.get(User, user_id)
            if user is None:
                raise NotFoundError("User not found", details={"user_id": str(user_id)})
            return user

        ext = (external_id or "system:default").strip()
        user = db.scalar(select(User).where(User.external_id == ext))
        if user is not None:
            return user

        username = ext.split(":", 1)[-1][:128] or "user"
        user = User(external_id=ext, username=username, display_name=username)
        db.add(user)
        db.flush()
        return user

    @staticmethod
    def _resolve_repository(
        db: Session,
        *,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID | None,
        full_name: str | None,
    ) -> Repository:
        if repository_id is not None:
            repo = db.scalar(
                select(Repository).where(
                    Repository.id == repository_id,
                    Repository.workspace_id == workspace_id,
                )
            )
            if repo is None:
                raise NotFoundError(
                    "Repository not found in workspace",
                    details={"repository_id": str(repository_id)},
                )
            return repo

        if full_name:
            repo = db.scalar(
                select(Repository).where(
                    Repository.workspace_id == workspace_id,
                    Repository.full_name == full_name.strip(),
                )
            )
            if repo is None:
                raise NotFoundError(
                    f"Repository '{full_name}' not found in workspace. "
                    "Register and index it first.",
                    details={"repository": full_name},
                )
            return repo

        repos = list(
            db.scalars(select(Repository).where(Repository.workspace_id == workspace_id)).all()
        )
        if len(repos) == 1:
            return repos[0]
        if not repos:
            raise NotFoundError(
                "No repositories registered in workspace. Register and index one first."
            )
        raise ValidationError(
            "Multiple repositories exist in workspace; specify repository_id or repository."
        )
