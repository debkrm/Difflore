"""Version 1 usage/cost reporting, audit query, workspace export, and retention endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from difflore.api.deps import get_app_settings, get_db_session
from difflore.core.auth import (
    Principal,
    get_optional_principal,
    get_user_workspace_ids,
    require_workspace_role,
)
from difflore.core.config import Settings
from difflore.core.errors import AuthorizationError, NotFoundError
from difflore.core.observability import record_audit_event
from difflore.db.base import utc_now
from difflore.db.models import (
    ActionClass,
    AuditEvent,
    Conversation,
    IndexingJob,
    Message,
    Repository,
    ToolExecution,
    UsageRecord,
    Workspace,
)

router = APIRouter(tags=["governance", "usage"])


class UsageRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_id: str
    workspace_id: uuid.UUID | None
    user_id: uuid.UUID | None
    repository_id: uuid.UUID | None
    commit_sha: str | None
    task_type: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    tool_calls_count: int
    indexing_chunks: int
    latency_ms: int
    estimated_cost_micros: int
    created_at: datetime


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_id: str
    workspace_id: uuid.UUID | None
    user_id: uuid.UUID | None
    repository_id: uuid.UUID | None
    branch: str | None
    commit_sha: str | None
    tool_name: str
    action_class: str
    approval_id: uuid.UUID | None
    approved_by_user_id: uuid.UUID | None
    target_summary: str
    outcome: str
    artifact_refs: list[str]
    duration_ms: int
    created_at: datetime


@router.get("/usage/summary")
def get_usage_summary(
    workspace_id: uuid.UUID | None = Query(default=None),
    repository_id: uuid.UUID | None = Query(default=None),
    user_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> dict[str, Any]:
    """Return aggregated token, tool-call, indexing, latency, and cost metrics."""
    stmt = select(UsageRecord)
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="viewer")
        stmt = stmt.where(UsageRecord.workspace_id == workspace_id)
    elif principal is not None:
        ws_ids = get_user_workspace_ids(db, principal.user_id)
        if not ws_ids:
            return {
                "total_tasks": 0,
                "total_tokens": 0,
                "total_tool_calls": 0,
                "total_indexing_chunks": 0,
                "avg_latency_ms": 0.0,
                "estimated_cost_usd": 0.0,
                "by_task_type": {},
            }
        stmt = stmt.where(UsageRecord.workspace_id.in_(ws_ids))

    if repository_id is not None:
        stmt = stmt.where(UsageRecord.repository_id == repository_id)
    if user_id is not None:
        stmt = stmt.where(UsageRecord.user_id == user_id)

    records = list(db.scalars(stmt).all())
    by_task: dict[str, dict[str, Any]] = {}
    total_tokens = 0
    total_tool_calls = 0
    total_chunks = 0
    total_cost_micros = 0
    total_latency_ms = 0

    for rec in records:
        total_tokens += rec.total_tokens
        total_tool_calls += rec.tool_calls_count
        total_chunks += rec.indexing_chunks
        total_cost_micros += rec.estimated_cost_micros
        total_latency_ms += rec.latency_ms

        bucket = by_task.setdefault(
            rec.task_type,
            {
                "count": 0,
                "total_tokens": 0,
                "tool_calls": 0,
                "indexing_chunks": 0,
                "estimated_cost_usd": 0.0,
            },
        )
        bucket["count"] += 1
        bucket["total_tokens"] += rec.total_tokens
        bucket["tool_calls"] += rec.tool_calls_count
        bucket["indexing_chunks"] += rec.indexing_chunks
        bucket["estimated_cost_usd"] = round(
            bucket["estimated_cost_usd"] + rec.estimated_cost_micros / 1_000_000.0, 6
        )

    count = len(records)
    return {
        "total_tasks": count,
        "total_tokens": total_tokens,
        "total_tool_calls": total_tool_calls,
        "total_indexing_chunks": total_chunks,
        "avg_latency_ms": round(total_latency_ms / count, 2) if count else 0.0,
        "estimated_cost_usd": round(total_cost_micros / 1_000_000.0, 6),
        "by_task_type": by_task,
    }


@router.get("/usage/records", response_model=list[UsageRecordResponse])
def list_usage_records(
    workspace_id: uuid.UUID | None = Query(default=None),
    repository_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[UsageRecordResponse]:
    """List per-task usage and cost records."""
    stmt = select(UsageRecord).order_by(UsageRecord.created_at.desc()).limit(limit)
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="viewer")
        stmt = stmt.where(UsageRecord.workspace_id == workspace_id)
    elif principal is not None:
        ws_ids = get_user_workspace_ids(db, principal.user_id)
        if not ws_ids:
            return []
        stmt = stmt.where(UsageRecord.workspace_id.in_(ws_ids))
    if repository_id is not None:
        stmt = stmt.where(UsageRecord.repository_id == repository_id)
    return [UsageRecordResponse.model_validate(r) for r in db.scalars(stmt).all()]


@router.get("/audit/events", response_model=list[AuditEventResponse])
def list_audit_events(
    workspace_id: uuid.UUID | None = Query(default=None),
    repository_id: uuid.UUID | None = Query(default=None),
    user_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[AuditEventResponse]:
    """Query immutable audit events showing who did what, on which repo/commit."""
    stmt = select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="viewer")
        stmt = stmt.where(AuditEvent.workspace_id == workspace_id)
    elif principal is not None:
        ws_ids = get_user_workspace_ids(db, principal.user_id)
        if not ws_ids:
            return []
        stmt = stmt.where(AuditEvent.workspace_id.in_(ws_ids))
    if repository_id is not None:
        stmt = stmt.where(AuditEvent.repository_id == repository_id)
    if user_id is not None:
        stmt = stmt.where(AuditEvent.user_id == user_id)
    return [AuditEventResponse.model_validate(e) for e in db.scalars(stmt).all()]


@router.get("/workspaces/{workspace_id}/export")
def export_workspace_data(
    workspace_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> dict[str, Any]:
    """Export workspace repositories, conversations, usage, and audit history as JSON."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise NotFoundError("Workspace not found", details={"workspace_id": str(workspace_id)})
    require_workspace_role(db, workspace_id, principal, min_role="admin")

    repos = list(
        db.scalars(select(Repository).where(Repository.workspace_id == workspace_id)).all()
    )
    convos = list(
        db.scalars(select(Conversation).where(Conversation.workspace_id == workspace_id)).all()
    )
    convo_ids = [c.id for c in convos]
    messages = (
        list(db.scalars(select(Message).where(Message.conversation_id.in_(convo_ids))).all())
        if convo_ids
        else []
    )
    usage = list(
        db.scalars(select(UsageRecord).where(UsageRecord.workspace_id == workspace_id)).all()
    )
    audits = list(
        db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == workspace_id)).all()
    )

    record_audit_event(
        db,
        tool_name="workspace_export",
        action_class=ActionClass.READ_ONLY.value,
        target_summary=f"Exported workspace {ws.slug}",
        outcome="succeeded",
        workspace_id=workspace_id,
        user_id=principal.user_id if principal else None,
    )

    return {
        "exported_at": utc_now().isoformat(),
        "workspace": {
            "id": str(ws.id),
            "name": ws.name,
            "slug": ws.slug,
            "created_at": ws.created_at.isoformat(),
        },
        "repositories": [
            {
                "id": str(r.id),
                "full_name": r.full_name,
                "provider": r.provider,
                "default_branch": r.default_branch,
            }
            for r in repos
        ],
        "conversations": [
            {
                "id": str(c.id),
                "repository_id": str(c.repository_id) if c.repository_id else None,
                "title": c.title,
                "created_at": c.created_at.isoformat(),
            }
            for c in convos
        ],
        "messages_count": len(messages),
        "usage_records": [
            UsageRecordResponse.model_validate(u).model_dump(mode="json") for u in usage
        ],
        "audit_events": [
            AuditEventResponse.model_validate(a).model_dump(mode="json") for a in audits
        ],
    }


@router.post("/governance/retention/run")
def run_data_retention(
    workspace_id: uuid.UUID | None = Query(default=None),
    dry_run: bool = Query(default=False),
    x_auth_bootstrap_secret: str | None = Header(default=None),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> dict[str, Any]:
    """Purge expired conversations, jobs, tool executions, usage, and audit records."""
    if workspace_id is not None:
        require_workspace_role(db, workspace_id, principal, min_role="admin")
    elif principal is not None or settings.auth_enabled:
        expected = (
            settings.auth_bootstrap_secret.get_secret_value()
            if settings.auth_bootstrap_secret is not None
            else None
        )
        if not expected or x_auth_bootstrap_secret != expected:
            raise AuthorizationError(
                "workspace_id (with admin role) or bootstrap secret required for global retention"
            )

    now = utc_now()
    convo_cutoff = now - timedelta(days=settings.retention_days_conversations)
    job_cutoff = now - timedelta(days=settings.retention_days_jobs)
    usage_cutoff = now - timedelta(days=settings.retention_days_usage)
    audit_cutoff = now - timedelta(days=settings.retention_days_audit_events)

    convo_filter = Conversation.created_at < convo_cutoff
    job_filter = IndexingJob.created_at < job_cutoff
    tool_filter = ToolExecution.created_at < job_cutoff
    usage_filter = UsageRecord.created_at < usage_cutoff
    audit_filter = AuditEvent.created_at < audit_cutoff

    if workspace_id is not None:
        convo_filter = convo_filter & (Conversation.workspace_id == workspace_id)
        job_filter = job_filter & (IndexingJob.workspace_id == workspace_id)
        tool_filter = tool_filter & (ToolExecution.workspace_id == workspace_id)
        usage_filter = usage_filter & (UsageRecord.workspace_id == workspace_id)
        audit_filter = audit_filter & (AuditEvent.workspace_id == workspace_id)

    expired_convos = len(db.scalars(select(Conversation.id).where(convo_filter)).all())
    expired_jobs = len(db.scalars(select(IndexingJob.id).where(job_filter)).all())
    expired_tools = len(db.scalars(select(ToolExecution.id).where(tool_filter)).all())
    expired_usage = len(db.scalars(select(UsageRecord.id).where(usage_filter)).all())
    expired_audits = len(db.scalars(select(AuditEvent.id).where(audit_filter)).all())

    if not dry_run:
        db.execute(delete(Conversation).where(convo_filter))
        db.execute(delete(IndexingJob).where(job_filter))
        db.execute(delete(ToolExecution).where(tool_filter))
        db.execute(delete(UsageRecord).where(usage_filter))
        db.execute(delete(AuditEvent).where(audit_filter))
        db.commit()
        record_audit_event(
            db,
            tool_name="retention_purge",
            action_class=ActionClass.MUTATING.value,
            target_summary=(
                f"Purged conversations={expired_convos}, jobs={expired_jobs}, "
                f"tools={expired_tools}, usage={expired_usage}, audits={expired_audits}"
            ),
            outcome="succeeded",
            workspace_id=workspace_id,
            user_id=principal.user_id if principal else None,
        )

    return {
        "dry_run": dry_run,
        "deleted": {
            "conversations": expired_convos,
            "indexing_jobs": expired_jobs,
            "tool_executions": expired_tools,
            "usage_records": expired_usage,
            "audit_events": expired_audits,
        },
    }
