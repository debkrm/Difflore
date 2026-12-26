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


class RetrievalSearchRequest(BaseModel):
    """Request body for hybrid/vector/lexical RAG retrieval."""

    query: str = Field(min_length=1, max_length=2000)
    mode: Literal["vector", "lexical", "hybrid"] = "hybrid"
    top_k: int = Field(default=8, ge=1, le=50)
    rerank: bool = True
    char_budget: int = Field(default=16000, ge=500, le=100000)
    repository_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    branch_name: str | None = None
    language: str | None = None
    file_path_prefix: str | None = None
    symbol_name: str | None = None
    symbol_type: str | None = None


class ChunkCitationResponse(BaseModel):
    """Source citation attached to assembled RAG context."""

    chunk_id: str
    repository: str
    branch: str
    commit_sha: str
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int
    score: float


class RetrievedChunkResponse(BaseModel):
    """Single retrieved chunk with score and source metadata."""

    chunk_id: str
    repository_id: str
    repo_full_name: str
    branch_id: str
    branch_name: str
    commit_sha: str
    file_path: str
    symbol_name: str
    symbol_type: str
    language: str
    start_line: int
    end_line: int
    content: str
    score: float
    source_mode: str


class RetrievalSearchResponse(BaseModel):
    """Response body for RAG retrieval search."""

    query: str
    mode: str
    cached: bool
    context_text: str
    total_chars: int
    dropped_chunks: int
    citations: list[ChunkCitationResponse]
    results: list[RetrievedChunkResponse]


class EmbeddingSyncResponse(BaseModel):
    """Result of syncing repository chunks into Qdrant."""

    repository_id: uuid.UUID
    branch_id: uuid.UUID | None = None
    synced_chunks: int


class AskRequest(BaseModel):
    """Request body for `/api/v1/ask` and `/api/v1/ask/stream`."""

    question: str = Field(min_length=1, max_length=4000)
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    repository: str | None = Field(default=None, max_length=256)
    branch: str | None = Field(default=None, max_length=256)
    path_filter: str | None = Field(default=None, max_length=512)
    user_id: uuid.UUID | None = None
    user_external_id: str | None = Field(default=None, max_length=128)
    conversation_id: uuid.UUID | None = None
    channel_id: str | None = Field(default=None, max_length=128)


class AskToolCallSummary(BaseModel):
    """Summary of a read-only tool call executed during `/ask`."""

    step: int
    tool_name: str
    arguments: dict[str, Any]
    thought: str


class AskResponse(BaseModel):
    """Response body for `POST /api/v1/ask`."""

    request_id: str
    conversation_id: uuid.UUID
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repository: str
    branch: str
    commit_sha: str | None = None
    answer: str
    confidence: Literal["high", "medium", "low"]
    status: str
    steps_used: int
    tokens_used: int
    citations: list[ChunkCitationResponse]
    tool_calls: list[AskToolCallSummary]


class ConversationMessageResponse(BaseModel):
    """Serialized message in a persisted conversation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    metadata_json: dict[str, Any]
    created_at: datetime


class FixRequest(BaseModel):
    """Request body for `POST /api/v1/fix` (proposal mode)."""

    error_input: str = Field(min_length=1, max_length=16000)
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    repository: str | None = Field(default=None, max_length=256)
    branch: str | None = Field(default=None, max_length=256)
    test_target: str | None = Field(default=None, max_length=512)
    user_id: uuid.UUID | None = None
    user_external_id: str | None = Field(default=None, max_length=128)


class FixResponse(BaseModel):
    """Structured proposal-mode diagnosis response from `POST /api/v1/fix`."""

    request_id: str
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repository: str
    branch: str
    commit_sha: str | None = None
    status: Literal["diagnosed", "insufficient_evidence"]
    bug_category: str
    bug_category_label: str
    classifier_confidence: float
    evidence_signals: list[str]
    root_cause: str
    diagnosis_confidence: Literal["high", "medium", "low"]
    citations: list[ChunkCitationResponse]
    proposed_diff: str | None = None
    patch_valid: bool
    patch_validation_errors: list[str]
    touched_files: list[str]
    diff_sha256: str
    artifact_ref: str | None = None
    selected_tests: list[str]
    test_plan: list[str]
    missing_evidence: list[str]


class PrProposeRequest(BaseModel):
    """Request body for `POST /api/v1/pr/propose`."""

    task: str = Field(min_length=1, max_length=4000)
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    repository: str | None = Field(default=None, max_length=256)
    branch: str | None = Field(default=None, max_length=256)
    working_branch: str | None = Field(default=None, max_length=256)
    test_command: str = Field(default="pytest -q", min_length=1, max_length=512)
    user_id: uuid.UUID | None = None
    user_external_id: str | None = Field(default=None, max_length=128)
    conversation_id: uuid.UUID | None = None


class PrProposeResponse(BaseModel):
    """Response body for `POST /api/v1/pr/propose` awaiting explicit approval."""

    proposal_id: uuid.UUID
    approval_id: uuid.UUID
    request_id: str
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repository: str
    base_branch: str
    working_branch: str
    status: str
    task: str
    proposed_diff: str
    touched_files: list[str]
    diff_sha256: str
    artifact_ref: str
    action_bundle: dict[str, Any]
    rollback_guidance: list[str]


class PrApproveRequest(BaseModel):
    """Request body for `POST /api/v1/pr/{proposal_id}/approve`."""

    approved: bool
    clone_url: str | None = Field(default=None, max_length=1024)
    push_branch: bool = True
    user_id: uuid.UUID | None = None
    user_external_id: str | None = Field(default=None, max_length=128)


class PrApproveResponse(BaseModel):
    """Response body for `POST /api/v1/pr/{proposal_id}/approve`."""

    proposal_id: uuid.UUID
    approval_id: uuid.UUID
    request_id: str
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repository: str
    base_branch: str
    working_branch: str
    status: str
    commit_sha: str | None = None
    pr_url: str | None = None
    pr_number: int | None = None
    test_before_passed: bool | None = None
    test_after_passed: bool | None = None
    artifact_refs: list[str] = Field(default_factory=list)
    rollback_guidance: list[str] = Field(default_factory=list)
    error_message: str | None = None


class PrStatusResponse(BaseModel):
    """Response body for `GET /api/v1/pr/{proposal_id}`."""

    proposal_id: uuid.UUID
    status: str
    repository_id: uuid.UUID
    base_branch: str
    working_branch: str
    task: str
    touched_files: list[str]
    action_bundle: dict[str, Any]
    result: dict[str, Any] | None = None


class DocsProposeRequest(BaseModel):
    """Request body for `POST /api/v1/docs/propose`."""

    target: str = Field(min_length=1, max_length=256)
    instructions: str | None = Field(default=None, max_length=2000)
    workspace_id: uuid.UUID | None = None
    repository_id: uuid.UUID | None = None
    repository: str | None = Field(default=None, max_length=256)
    branch: str | None = Field(default=None, max_length=256)
    working_branch: str | None = Field(default=None, max_length=256)
    test_command: str = Field(default="pytest -q", min_length=1, max_length=512)
    user_id: uuid.UUID | None = None
    user_external_id: str | None = Field(default=None, max_length=128)
    conversation_id: uuid.UUID | None = None


class DocsProposeResponse(BaseModel):
    """Response body for `POST /api/v1/docs/propose` awaiting explicit approval."""

    proposal_id: uuid.UUID
    approval_id: uuid.UUID
    request_id: str
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repository: str
    base_branch: str
    working_branch: str
    status: str
    target: str
    summary: str
    proposed_diff: str
    touched_files: list[str]
    diff_sha256: str
    validation_warnings: list[str]
    discovery: dict[str, Any]
    citations: list[ChunkCitationResponse]
    artifact_ref: str
    action_bundle: dict[str, Any]
    rollback_guidance: list[str]
