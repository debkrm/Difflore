"""Scoped conversation history and memory persistence."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.agent.llm import LLMMessage
from difflore.core.errors import NotFoundError
from difflore.db.models import Conversation, Message


class ConversationMemoryStore:
    """Manages conversation threads scoped to (workspace_id, repository_id, user_id)."""

    def get_or_create_conversation(
        self,
        db: Session,
        *,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID | None,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None = None,
        channel_id: str | None = None,
        title: str | None = None,
    ) -> Conversation:
        """Load an existing scoped conversation or create a new one."""
        if conversation_id is not None:
            stmt = select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == workspace_id,
                Conversation.user_id == user_id,
            )
            if repository_id is not None:
                stmt = stmt.where(Conversation.repository_id == repository_id)
            existing = db.scalar(stmt)
            if existing is None:
                raise NotFoundError(
                    "Conversation not found in this workspace/repository scope",
                    details={"conversation_id": str(conversation_id)},
                )
            return existing

        conversation = Conversation(
            workspace_id=workspace_id,
            repository_id=repository_id,
            user_id=user_id,
            channel_id=channel_id,
            title=title[:256] if title else None,
        )
        db.add(conversation)
        db.flush()
        return conversation

    def load_recent_messages(
        self,
        db: Session,
        conversation_id: uuid.UUID,
        *,
        limit: int = 20,
    ) -> list[LLMMessage]:
        """Return recent user/assistant messages in chronological order."""
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        rows = list(db.scalars(stmt).all())
        rows.reverse()
        messages: list[LLMMessage] = []
        for row in rows:
            if row.role in {"user", "assistant"}:
                messages.append(LLMMessage(role=row.role, content=row.content))  # type: ignore[arg-type]
        return messages

    def append_turn(
        self,
        db: Session,
        *,
        conversation_id: uuid.UUID,
        user_content: str,
        assistant_content: str,
        assistant_metadata: dict[str, Any] | None = None,
    ) -> tuple[Message, Message]:
        """Persist a user question and assistant reply to the conversation."""
        user_msg = Message(
            conversation_id=conversation_id,
            role="user",
            content=user_content,
            metadata_json={},
        )
        assistant_msg = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=assistant_content,
            metadata_json=assistant_metadata or {},
        )
        db.add_all([user_msg, assistant_msg])
        db.flush()
        return user_msg, assistant_msg
