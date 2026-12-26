"""Pydantic request and response schemas for Milestone 1 endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Liveness response for GET /health."""

    status: Literal["ok"] = "ok"
    service: str = "difflore-api"
    version: str
    environment: str


class DependencyCheck(BaseModel):
    """Readiness state for a single backing service."""

    status: Literal["ok", "unavailable"]
    detail: str | None = None


class ReadinessResponse(BaseModel):
    """Readiness response for GET /ready."""

    status: Literal["ready", "degraded"]
    dependencies: dict[str, DependencyCheck]


class ApiInfoResponse(BaseModel):
    """Service metadata returned under /api/v1/info."""

    name: str = "difflore"
    api_version: str = "v1"
    version: str
    environment: str
    llm_provider: str
    embedding_provider: str


class JobCreateRequest(BaseModel):
    """Request body for submitting a background job."""

    job_type: Literal["sample", "repo_index", "repo_reindex"] = "sample"
    payload: dict[str, Any] = Field(default_factory=dict)
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    max_retries: int = Field(default=3, ge=1, le=10)


class JobResponse(BaseModel):
    """Serialized representation of a persisted background job."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    job_type: str
    status: str
    rq_job_id: str | None = None
    attempts: int
    max_retries: int
    payload_json: dict[str, Any]
    progress_json: dict[str, Any] = Field(default_factory=dict)
    result_json: dict[str, Any] | None = None
    error_message: str | None = None
    artifact_ref: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class IndexingProgressEventResponse(BaseModel):
    """Serialized progress event emitted by an indexing job."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    stage: str
    message: str
    processed_files: int
    total_files: int
    chunks_created: int
    failed_files: int
    metadata_json: dict[str, Any]
    created_at: datetime


class RepositoryCreateRequest(BaseModel):
    """Register or look up a repository for indexing."""

    workspace_id: uuid.UUID | None = None
    owner: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    default_branch: str = Field(default="main", min_length=1, max_length=128)
    provider: str = Field(default="github", min_length=1, max_length=32)


class RepositoryResponse(BaseModel):
    """Serialized repository record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    provider: str
    owner: str
    name: str
    full_name: str
    default_branch: str
    created_at: datetime
    updated_at: datetime


class RepositoryIndexRequest(BaseModel):
    """Trigger incremental or full repository indexing."""

    clone_url: str = Field(min_length=1)
    branch: str | None = None
    commit_sha: str | None = None
    mode: Literal["incremental", "full"] = "incremental"
    max_retries: int = Field(default=3, ge=1, le=10)


class RepositoryIndexingStatusResponse(BaseModel):
    """Current indexing state, counts, and recent job progress for a repository."""

    repository_id: uuid.UUID
    full_name: str
    default_branch: str
    indexed_files: int
    failed_files: int
    total_chunks: int
    latest_job: JobResponse | None = None
    recent_events: list[IndexingProgressEventResponse] = Field(default_factory=list)


class CodeChunkResponse(BaseModel):
    """Serialized code or documentation chunk with exact source traceability."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    commit_sha: str
    file_path: str
    chunk_index: int
    symbol_name: str
    symbol_type: str
    language: str
    start_line: int
    end_line: int
    content: str
    content_sha256: str
    imports_json: list[str]
    related_symbols_json: list[str]
    parent_chunk_id: uuid.UUID | None = None
    metadata_json: dict[str, Any]
