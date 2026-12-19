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

    job_type: Literal["sample"] = "sample"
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
    result_json: dict[str, Any] | None = None
    error_message: str | None = None
    artifact_ref: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
