"""MCP resource discovery and workspace-scoped reading for Difflore."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from difflore.core.errors import AuthorizationError, NotFoundError, ValidationError
from difflore.db.models import (
    ActionApproval,
    ActionClass,
    AuditEvent,
    Branch,
    CodeChunk,
    IndexedFile,
    IndexingJob,
    Repository,
    ToolExecution,
)
from difflore.mcp.auth import McpPrincipal, resolve_scoped_repository
from difflore.mcp.schemas import McpResource, McpResourceContent, McpResourceTemplate

_WORKSPACE_REPOS_RE = re.compile(r"^difflore://workspaces/([^/]+)/repositories$")
_REPO_RESOURCE_RE = re.compile(
    r"^difflore://repositories/([^/]+)/([^/]+)/(summary|symbols|reports)$"
)


def list_resource_templates() -> list[McpResourceTemplate]:
    """Return parameterized MCP resource templates."""
    return [
        McpResourceTemplate(
            uriTemplate="difflore://workspaces/{workspace_id}/repositories",
            name="Workspace Repositories",
            description="List repositories registered in the authenticated workspace.",
        ),
        McpResourceTemplate(
            uriTemplate="difflore://repositories/{owner}/{name}/summary",
            name="Repository Summary",
            description="Repository metadata, language breakdown, and latest indexing status.",
        ),
        McpResourceTemplate(
            uriTemplate="difflore://repositories/{owner}/{name}/symbols",
            name="Indexed Symbols",
            description=(
                "Indexed code symbols (functions, classes, methods) with file and line ranges."
            ),
        ),
        McpResourceTemplate(
            uriTemplate="difflore://repositories/{owner}/{name}/reports",
            name="Recent Task Reports",
            description="Recent indexing jobs, tool executions, and approval records.",
        ),
    ]


def list_workspace_resources(db: Session, principal: McpPrincipal) -> list[McpResource]:
    """List concrete MCP resources scoped to `principal.workspace_id`."""
    resources: list[McpResource] = [
        McpResource(
            uri=f"difflore://workspaces/{principal.workspace_id}/repositories",
            name="Workspace Repositories",
            description=f"Repositories in workspace {principal.workspace_id}",
        )
    ]
    repos = (
        db.execute(
            select(Repository)
            .where(Repository.workspace_id == principal.workspace_id)
            .order_by(Repository.full_name)
        )
        .scalars()
        .all()
    )
    for repo in repos:
        owner, _, name = repo.full_name.partition("/")
        if not owner or not name:
            continue
        resources.extend(
            [
                McpResource(
                    uri=f"difflore://repositories/{owner}/{name}/summary",
                    name=f"{repo.full_name} Summary",
                    description=f"Summary and indexing status for {repo.full_name}",
                ),
                McpResource(
                    uri=f"difflore://repositories/{owner}/{name}/symbols",
                    name=f"{repo.full_name} Symbols",
                    description=f"Indexed symbols for {repo.full_name}",
                ),
                McpResource(
                    uri=f"difflore://repositories/{owner}/{name}/reports",
                    name=f"{repo.full_name} Reports",
                    description=f"Recent task reports for {repo.full_name}",
                ),
            ]
        )
    return resources


def _record_resource_audit(
    db: Session,
    principal: McpPrincipal,
    *,
    uri: str,
    repository_id: uuid.UUID | None = None,
    allowed: bool = True,
    reason: str | None = None,
) -> None:
    db.add(
        AuditEvent(
            request_id=f"mcp-res-{uuid.uuid4().hex[:12]}",
            workspace_id=principal.workspace_id,
            user_id=principal.user_id,
            repository_id=repository_id,
            tool_name="mcp.resources/read",
            action_class=ActionClass.READ_ONLY.value,
            target_summary=f"mcp:{principal.subject} uri={uri}",
            outcome="allowed" if allowed else f"denied:{reason or 'forbidden'}",
        )
    )
    db.commit()


def read_mcp_resource(
    db: Session,
    principal: McpPrincipal,
    uri: str,
) -> McpResourceContent:
    """Read a workspace-scoped Difflore resource by URI."""
    cleaned_uri = uri.strip()
    ws_match = _WORKSPACE_REPOS_RE.match(cleaned_uri)
    if ws_match:
        requested_ws = ws_match.group(1)
        if requested_ws != str(principal.workspace_id):
            _record_resource_audit(
                db, principal, uri=cleaned_uri, allowed=False, reason="cross_workspace_denied"
            )
            raise AuthorizationError(
                f"Workspace '{requested_ws}' is outside the authenticated MCP scope."
            )
        repos = (
            db.execute(
                select(Repository)
                .where(Repository.workspace_id == principal.workspace_id)
                .order_by(Repository.full_name)
            )
            .scalars()
            .all()
        )
        payload = {
            "workspace_id": str(principal.workspace_id),
            "repositories": [
                {
                    "id": str(r.id),
                    "full_name": r.full_name,
                    "provider": r.provider,
                    "default_branch": r.default_branch,
                    "created_at": r.created_at.isoformat(),
                }
                for r in repos
            ],
        }
        _record_resource_audit(db, principal, uri=cleaned_uri, allowed=True)
        return McpResourceContent(uri=cleaned_uri, text=json.dumps(payload, indent=2))

    repo_match = _REPO_RESOURCE_RE.match(cleaned_uri)
    if not repo_match:
        raise NotFoundError(f"Unknown MCP resource URI: '{cleaned_uri}'")

    owner, name, kind = repo_match.groups()
    repo_full_name = f"{owner}/{name}"
    try:
        repo = resolve_scoped_repository(db, principal, repo_full_name)
    except AuthorizationError as exc:
        _record_resource_audit(db, principal, uri=cleaned_uri, allowed=False, reason=exc.message)
        raise

    if kind == "summary":
        payload = _build_repository_summary(db, repo)
    elif kind == "symbols":
        payload = _build_repository_symbols(db, repo)
    elif kind == "reports":
        payload = _build_repository_reports(db, repo)
    else:
        raise ValidationError(f"Unsupported resource kind '{kind}'")

    _record_resource_audit(db, principal, uri=cleaned_uri, repository_id=repo.id, allowed=True)
    return McpResourceContent(uri=cleaned_uri, text=json.dumps(payload, indent=2))


def _build_repository_summary(db: Session, repo: Repository) -> dict[str, Any]:
    branches = db.execute(select(Branch).where(Branch.repository_id == repo.id)).scalars().all()
    file_count = (
        db.execute(
            select(func.count(IndexedFile.id)).where(IndexedFile.repository_id == repo.id)
        ).scalar_one()
        or 0
    )
    chunk_count = (
        db.execute(
            select(func.count(CodeChunk.id)).where(CodeChunk.repository_id == repo.id)
        ).scalar_one()
        or 0
    )
    lang_rows = db.execute(
        select(IndexedFile.language, func.count(IndexedFile.id))
        .where(IndexedFile.repository_id == repo.id)
        .group_by(IndexedFile.language)
    ).all()
    latest_job = (
        db.execute(
            select(IndexingJob)
            .where(IndexingJob.repository_id == repo.id)
            .order_by(IndexingJob.created_at.desc())
        )
        .scalars()
        .first()
    )
    return {
        "repository": repo.full_name,
        "repository_id": str(repo.id),
        "workspace_id": str(repo.workspace_id),
        "default_branch": repo.default_branch,
        "branches": [{"name": b.name, "head_commit_sha": b.head_commit_sha} for b in branches],
        "indexed_files": int(file_count),
        "indexed_chunks": int(chunk_count),
        "languages": {str(lang): int(cnt) for lang, cnt in lang_rows},
        "latest_indexing_job": (
            {
                "id": str(latest_job.id),
                "job_type": latest_job.job_type,
                "status": str(latest_job.status),
                "created_at": latest_job.created_at.isoformat(),
            }
            if latest_job is not None
            else None
        ),
    }


def _build_repository_symbols(db: Session, repo: Repository, *, limit: int = 200) -> dict[str, Any]:
    chunks = (
        db.execute(
            select(CodeChunk)
            .where(CodeChunk.repository_id == repo.id)
            .order_by(CodeChunk.file_path, CodeChunk.start_line)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "repository": repo.full_name,
        "count": len(chunks),
        "truncated": len(chunks) >= limit,
        "symbols": [
            {
                "symbol_name": c.symbol_name,
                "symbol_type": c.symbol_type,
                "file_path": c.file_path,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "language": c.language,
            }
            for c in chunks
        ],
    }


def _build_repository_reports(db: Session, repo: Repository, *, limit: int = 20) -> dict[str, Any]:
    jobs = (
        db.execute(
            select(IndexingJob)
            .where(IndexingJob.repository_id == repo.id)
            .order_by(IndexingJob.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    executions = (
        db.execute(
            select(ToolExecution)
            .where(ToolExecution.repository_id == repo.id)
            .order_by(ToolExecution.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    approvals = (
        db.execute(
            select(ActionApproval)
            .where(ActionApproval.repository_id == repo.id)
            .order_by(ActionApproval.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "repository": repo.full_name,
        "indexing_jobs": [
            {
                "id": str(j.id),
                "job_type": j.job_type,
                "status": str(j.status),
                "created_at": j.created_at.isoformat(),
            }
            for j in jobs
        ],
        "recent_tool_executions": [
            {
                "id": str(t.id),
                "tool_name": t.tool_name,
                "action_class": str(t.action_class),
                "status": t.status,
                "duration_ms": t.duration_ms,
                "created_at": t.created_at.isoformat(),
            }
            for t in executions
        ],
        "recent_approvals": [
            {
                "id": str(a.id),
                "task_description": a.task_description,
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a in approvals
        ],
    }
