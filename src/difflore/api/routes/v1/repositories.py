"""Version 1 repository registration, indexing, status, and chunk endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.api.deps import get_app_settings, get_db_session, get_job_queue, get_qdrant_client
from difflore.api.schemas import (
    CodeChunkResponse,
    IndexingProgressEventResponse,
    JobResponse,
    RepositoryCreateRequest,
    RepositoryIndexingStatusResponse,
    RepositoryIndexRequest,
    RepositoryResponse,
)
from difflore.core.auth import Principal, get_optional_principal, require_workspace_role
from difflore.core.config import Settings
from difflore.core.errors import NotFoundError, ServiceUnavailableError
from difflore.core.observability import record_audit_event
from difflore.db.models import (
    ActionClass,
    Branch,
    CodeChunk,
    IndexingJob,
    IndexingProgressEvent,
    Repository,
    User,
    Workspace,
)
from difflore.rag.git_workspace import validate_clone_url
from difflore.rag.indexer import get_repository_indexing_counts
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.worker.queue import JobQueueService

router = APIRouter(prefix="/repositories", tags=["repositories"])


def _get_or_create_default_workspace(db: Session) -> Workspace:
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
    db.commit()
    db.refresh(ws)
    return ws


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
def register_repository(
    request: RepositoryCreateRequest,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> RepositoryResponse:
    """Register or retrieve a repository in a workspace."""
    workspace_id = request.workspace_id
    if workspace_id is None:
        workspace_id = _get_or_create_default_workspace(db).id
    require_workspace_role(db, workspace_id, principal, min_role="member")

    full_name = f"{request.owner}/{request.name}"
    existing = db.scalar(
        select(Repository).where(
            Repository.workspace_id == workspace_id,
            Repository.full_name == full_name,
        )
    )
    if existing is not None:
        return RepositoryResponse.model_validate(existing)

    repo = Repository(
        workspace_id=workspace_id,
        provider=request.provider,
        owner=request.owner,
        name=request.name,
        full_name=full_name,
        default_branch=request.default_branch,
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return RepositoryResponse.model_validate(repo)


@router.post(
    "/{repository_id}/index",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_repository_index(
    repository_id: uuid.UUID,
    request: RepositoryIndexRequest,
    db: Session = Depends(get_db_session),
    job_queue: JobQueueService = Depends(get_job_queue),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> JobResponse:
    """Enqueue an incremental or full repository indexing job."""
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found", details={"repository_id": str(repository_id)})
    require_workspace_role(db, repo.workspace_id, principal, min_role="member")

    validated_url = validate_clone_url(
        request.clone_url, allow_local=settings.ingestion_allow_local_clone
    )
    job_type = "repo_reindex" if request.mode == "full" else "repo_index"
    payload = {
        "clone_url": validated_url,
        "branch": request.branch or repo.default_branch,
        "commit_sha": request.commit_sha,
        "mode": request.mode,
    }
    try:
        job = job_queue.submit_job(
            db,
            job_type=job_type,
            payload=payload,
            workspace_id=repo.workspace_id,
            repository_id=repo.id,
            max_retries=request.max_retries,
        )
    except RedisError as exc:
        raise ServiceUnavailableError("Redis job queue is unavailable") from exc
    return JobResponse.model_validate(job)


@router.get("/{repository_id}/indexing-status", response_model=RepositoryIndexingStatusResponse)
def get_repository_indexing_status(
    repository_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> RepositoryIndexingStatusResponse:
    """Return aggregate indexing counts, latest job, and recent progress events."""
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found", details={"repository_id": str(repository_id)})
    require_workspace_role(db, repo.workspace_id, principal, min_role="viewer")

    counts = get_repository_indexing_counts(db, repo.id)
    latest_job = db.scalar(
        select(IndexingJob)
        .where(IndexingJob.repository_id == repo.id)
        .order_by(IndexingJob.created_at.desc())
        .limit(1)
    )
    events: list[IndexingProgressEvent] = []
    if latest_job is not None:
        events = list(
            db.scalars(
                select(IndexingProgressEvent)
                .where(IndexingProgressEvent.job_id == latest_job.id)
                .order_by(IndexingProgressEvent.created_at.asc())
            ).all()
        )

    return RepositoryIndexingStatusResponse(
        repository_id=repo.id,
        full_name=repo.full_name,
        default_branch=repo.default_branch,
        indexed_files=counts["indexed_files"],
        failed_files=counts["failed_files"],
        total_chunks=counts["total_chunks"],
        latest_job=JobResponse.model_validate(latest_job) if latest_job else None,
        recent_events=[IndexingProgressEventResponse.model_validate(ev) for ev in events],
    )


@router.get("/{repository_id}/chunks", response_model=list[CodeChunkResponse])
def list_repository_chunks(
    repository_id: uuid.UUID,
    file_path: str | None = Query(default=None),
    symbol_type: str | None = Query(default=None),
    language: str | None = Query(default=None),
    branch: str | None = Query(default=None),
    commit_sha: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
    principal: Principal | None = Depends(get_optional_principal),
) -> list[CodeChunkResponse]:
    """List indexed chunks for a repository with line-range traceability."""
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found", details={"repository_id": str(repository_id)})
    require_workspace_role(db, repo.workspace_id, principal, min_role="viewer")

    stmt = select(CodeChunk).where(CodeChunk.repository_id == repo.id)
    if branch is not None:
        branch_row = db.scalar(
            select(Branch).where(Branch.repository_id == repo.id, Branch.name == branch)
        )
        if branch_row is None:
            return []
        stmt = stmt.where(CodeChunk.branch_id == branch_row.id)
    if commit_sha is not None:
        stmt = stmt.where(CodeChunk.commit_sha == commit_sha)
    if file_path is not None:
        stmt = stmt.where(CodeChunk.file_path == file_path)
    if symbol_type is not None:
        stmt = stmt.where(CodeChunk.symbol_type == symbol_type)
    if language is not None:
        stmt = stmt.where(CodeChunk.language == language)
    stmt = (
        stmt.order_by(CodeChunk.file_path.asc(), CodeChunk.chunk_index.asc())
        .limit(limit)
        .offset(offset)
    )
    chunks = list(db.scalars(stmt).all())
    return [CodeChunkResponse.model_validate(chunk) for chunk in chunks]


@router.delete("/{repository_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_repository(
    repository_id: uuid.UUID,
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
    principal: Principal | None = Depends(get_optional_principal),
) -> None:
    """Disconnect a repository, purge its indexed chunks and Qdrant vectors, and audit."""
    repo = db.get(Repository, repository_id)
    if repo is None:
        raise NotFoundError("Repository not found", details={"repository_id": str(repository_id)})
    require_workspace_role(db, repo.workspace_id, principal, min_role="admin")

    workspace_id = repo.workspace_id
    full_name = repo.full_name

    # Best-effort Qdrant vector cleanup (surface failure in metrics and audit summary)
    qdrant_cleanup_ok = True
    try:
        qdrant_gen = get_qdrant_client(settings)
        qdrant_client = next(qdrant_gen)
        try:
            store = QdrantChunkStore(
                qdrant_client,
                collection_name=settings.qdrant_collection_name,
            )
            store.delete_repository_branch(str(repository_id), branch_id=None)
        finally:
            try:
                next(qdrant_gen)
            except StopIteration:
                pass
    except Exception:
        qdrant_cleanup_ok = False
        from difflore.core.observability import metrics_registry

        metrics_registry.inc_counter(
            "difflore_qdrant_cleanup_failures_total",
            help_text="Total Qdrant vector cleanup failures during repository disconnect",
        )

    db.delete(repo)
    db.commit()

    cleanup_note = "" if qdrant_cleanup_ok else " (qdrant_cleanup_failed)"
    record_audit_event(
        db,
        tool_name="repository_disconnect",
        action_class=ActionClass.MUTATING.value,
        target_summary=(
            f"Disconnected repository {full_name} (repo_id={repository_id}){cleanup_note}"
        ),
        outcome="partial" if not qdrant_cleanup_ok else "succeeded",
        workspace_id=workspace_id,
        user_id=principal.user_id if principal else None,
        repository_id=None,
    )
