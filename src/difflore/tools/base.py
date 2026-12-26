"""Core tool contracts, path safety, secret redaction, and execution context."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ValidationError
from difflore.db.models import ActionClass
from difflore.rag.filters import BINARY_EXTENSIONS, should_ignore_path

if TYPE_CHECKING:
    import httpx

    from difflore.rag.retrieval import ChunkCitation, RetrievalService


_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*['\"]?([^\s'\"]{8,})"
    ),
    re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,})\b"),
)


def redact_secrets(text: str) -> str:
    """Redact common credential/token patterns before logging or returning tool output."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(
            lambda m: (
                f"{m.group(1)}=[REDACTED]" if m.lastindex and m.lastindex >= 2 else "[REDACTED]"
            ),
            redacted,
        )
    return redacted


def truncate_utf8(text: str, max_bytes: int) -> tuple[str, bool]:
    """Truncate text so the returned UTF-8 output (including marker) is <= `max_bytes`."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    marker = f"\n...[truncated to {max_bytes} bytes]"
    marker_bytes = marker.encode("utf-8")
    if max_bytes <= len(marker_bytes):
        return marker_bytes[:max_bytes].decode("utf-8", errors="ignore"), True
    budget = max_bytes - len(marker_bytes)
    truncated = encoded[:budget].decode("utf-8", errors="ignore")
    return f"{truncated}{marker}", True


def resolve_safe_repo_path(repo_root: Path, relative_path: str) -> Path:
    """Canonicalize a relative path and verify containment inside `repo_root`."""
    cleaned = (relative_path or "").strip().lstrip("/")
    if not cleaned:
        raise ValidationError("file_path must not be empty")
    if "\x00" in cleaned:
        raise ValidationError("file_path contains null byte")

    root_resolved = repo_root.resolve()
    candidate = (root_resolved / cleaned).resolve()
    try:
        rel = candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValidationError(
            "Path escapes repository root",
            details={"path": relative_path},
        ) from exc

    if ".git" in rel.parts:
        raise ValidationError(
            "Access to .git internals is forbidden", details={"path": relative_path}
        )
    ignored, reason = should_ignore_path(rel, max_size_bytes=512_000)
    if ignored:
        raise ValidationError(
            f"Access to path is forbidden ({reason})",
            details={"path": relative_path, "reason": reason},
        )
    if candidate.suffix.lower() in BINARY_EXTENSIONS:
        raise ValidationError(
            "Binary files cannot be read as text", details={"path": relative_path}
        )

    return candidate


@dataclass
class ToolExecutionContext:
    """Scoped runtime context passed to every read-only tool invocation."""

    request_id: str
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    repo_full_name: str
    branch_name: str
    branch_id: uuid.UUID | None = None
    commit_sha: str | None = None
    user_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    db: Session | None = None
    retrieval_service: RetrievalService | None = None
    repo_dir: Path | None = None
    settings: Settings = field(default_factory=get_settings)
    http_client: httpx.Client | None = None
    approval_id: uuid.UUID | None = None
    approved_by_user_id: uuid.UUID | None = None
    working_branch: str | None = None
    task_workspace: Any = None
    github_client: Any = None


@dataclass(frozen=True)
class ToolResult:
    """Normalized structured output returned by a tool execution."""

    tool_name: str
    ok: bool
    output: str
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: int = 0
    truncated: bool = False
    citations: list[ChunkCitation] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSpec:
    """Metadata and schema describing a registered tool."""

    name: str
    description: str
    action_class: ActionClass
    input_model: type[BaseModel]
    timeout_seconds: float
    max_output_bytes: int
