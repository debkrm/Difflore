"""Version 1 read-only /ask, SSE streaming, and conversation history endpoints."""

from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import asdict

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.agent.ask_service import AskRequestParams, AskService
from difflore.agent.orchestrator import AgentStreamEvent
from difflore.api.deps import get_app_settings, get_ask_service, get_db_session
from difflore.api.schemas import (
    AskRequest,
    AskResponse,
    AskToolCallSummary,
    ChunkCitationResponse,
    ConversationMessageResponse,
)
from difflore.core.auth import Principal, get_optional_principal, require_workspace_role
from difflore.core.config import Settings
from difflore.core.cost import active_llm_model, record_usage
from difflore.core.errors import NotFoundError
from difflore.core.logging import request_id_var
from difflore.db.models import Conversation, Message, User

router = APIRouter(tags=["ask"])


def _to_ask_params(body: AskRequest, request_id: str) -> AskRequestParams:
    return AskRequestParams(
        question=body.question,
        request_id=request_id,
        workspace_id=body.workspace_id,
        repository_id=body.repository_id,
        repository_full_name=body.repository,
        branch_name=body.branch,
        path_filter=body.path_filter,
        user_id=body.user_id,
        user_external_id=body.user_external_id,
        conversation_id=body.conversation_id,
        channel_id=body.channel_id,
    )


@router.post("/ask", response_model=AskResponse)
def ask_codebase(
    body: AskRequest,
    request: Request,
    db: Session = Depends(get_db_session),
    ask_service: AskService = Depends(get_ask_service),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> AskResponse:
    """Answer a read-only codebase question with grounded citations."""
    if body.workspace_id is not None:
        require_workspace_role(db, body.workspace_id, principal, min_role="viewer")
    req_id = getattr(request.state, "request_id", None) or request_id_var.get()
    started = time.perf_counter()
    params = _to_ask_params(body, req_id)
    if params.user_id is None and principal is not None:
        params = AskRequestParams(
            question=params.question,
            request_id=params.request_id,
            workspace_id=params.workspace_id,
            repository_id=params.repository_id,
            repository_full_name=params.repository_full_name,
            branch_name=params.branch_name,
            path_filter=params.path_filter,
            user_id=principal.user_id,
            user_external_id=params.user_external_id,
            conversation_id=params.conversation_id,
            channel_id=params.channel_id,
        )
    res = ask_service.ask(db, params)
    latency_ms = int((time.perf_counter() - started) * 1000)
    record_usage(
        db,
        task_type="ask",
        provider=settings.llm_provider,
        model=active_llm_model(settings),
        prompt_tokens=res.state.tokens_used,
        completion_tokens=0,
        tool_calls_count=len(res.state.tool_calls),
        latency_ms=latency_ms,
        workspace_id=res.workspace_id,
        user_id=params.user_id,
        repository_id=res.repository_id,
        commit_sha=res.commit_sha,
        request_id=req_id,
    )
    return AskResponse(
        request_id=res.state.request_id,
        conversation_id=res.conversation_id,
        workspace_id=res.workspace_id,
        repository_id=res.repository_id,
        repository=res.repo_full_name,
        branch=res.branch_name,
        commit_sha=res.commit_sha,
        answer=res.state.final_response or "",
        confidence=res.state.confidence,
        status=res.state.status,
        steps_used=res.state.steps_used,
        tokens_used=res.state.tokens_used,
        citations=[ChunkCitationResponse(**asdict(c)) for c in res.state.retrieved_context],
        tool_calls=[
            AskToolCallSummary(
                step=tc.step,
                tool_name=tc.tool_name,
                arguments=tc.arguments,
                thought=tc.thought,
            )
            for tc in res.state.tool_calls
        ],
    )


@router.post("/ask/stream")
def ask_codebase_stream(
    body: AskRequest,
    request: Request,
    db: Session = Depends(get_db_session),
    ask_service: AskService = Depends(get_ask_service),
) -> StreamingResponse:
    """Stream intermediate agent status and final `/ask` response over SSE."""
    req_id = getattr(request.state, "request_id", None) or request_id_var.get()
    event_queue: queue.Queue[AgentStreamEvent | None] = queue.Queue()
    cancel_event = threading.Event()

    def on_event(evt: AgentStreamEvent) -> None:
        if evt.event != "final":
            event_queue.put(evt)

    def worker() -> None:
        try:
            res = ask_service.ask(
                db,
                _to_ask_params(body, req_id),
                cancel_event=cancel_event,
                on_event=on_event,
            )
            event_queue.put(
                AgentStreamEvent(
                    event="final",
                    data={
                        "request_id": res.state.request_id,
                        "conversation_id": str(res.conversation_id),
                        "repository": res.repo_full_name,
                        "branch": res.branch_name,
                        "commit_sha": res.commit_sha,
                        "status": res.state.status,
                        "answer": res.state.final_response or "",
                        "confidence": res.state.confidence,
                        "steps_used": res.state.steps_used,
                        "tokens_used": res.state.tokens_used,
                        "citations": [asdict(c) for c in res.state.retrieved_context],
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001
            event_queue.put(
                AgentStreamEvent(
                    event="error",
                    data={"message": str(exc), "request_id": req_id},
                )
            )
        finally:
            event_queue.put(None)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    def sse_generator() -> Iterator[str]:
        try:
            while True:
                item = event_queue.get()
                if item is None:
                    break
                yield f"event: {item.event}\ndata: {json.dumps(item.data)}\n\n"
        finally:
            cancel_event.set()
            thread.join(timeout=5.0)

    return StreamingResponse(sse_generator(), media_type="text/event-stream")


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[ConversationMessageResponse],
)
def get_conversation_messages(
    conversation_id: uuid.UUID,
    workspace_id: uuid.UUID | None = Query(default=None),
    repository_id: uuid.UUID | None = Query(default=None),
    user_id: uuid.UUID | None = Query(default=None),
    user_external_id: str | None = Query(default=None),
    db: Session = Depends(get_db_session),
) -> list[ConversationMessageResponse]:
    """Retrieve persisted messages for a scoped conversation."""
    resolved_user_id = user_id
    if resolved_user_id is None:
        ext = (user_external_id or "system:default").strip()
        user = db.scalar(select(User).where(User.external_id == ext))
        if user is None:
            raise NotFoundError(
                "Conversation not found in this user/workspace scope",
                details={"conversation_id": str(conversation_id)},
            )
        resolved_user_id = user.id

    stmt = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == resolved_user_id,
    )
    if workspace_id is not None:
        stmt = stmt.where(Conversation.workspace_id == workspace_id)
    if repository_id is not None:
        stmt = stmt.where(Conversation.repository_id == repository_id)
    conv = db.scalar(stmt)
    if conv is None:
        raise NotFoundError(
            "Conversation not found",
            details={"conversation_id": str(conversation_id)},
        )

    msgs = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    ).all()
    return [ConversationMessageResponse.model_validate(m) for m in msgs]
