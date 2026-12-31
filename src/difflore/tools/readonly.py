"""Read-only tools for Milestone 4 (/ask agent)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.db.models import Branch, CodeChunk, IndexedFile
from difflore.rag.filters import BINARY_EXTENSIONS, should_ignore_path
from difflore.rag.qdrant_store import RetrievalFilters
from difflore.rag.retrieval import ChunkCitation, format_numbered_lines
from difflore.tools.base import (
    ToolExecutionContext,
    ToolResult,
    redact_secrets,
    resolve_safe_repo_path,
)

_SAFE_GIT_REF_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")


def format_citation(
    *,
    repo_full_name: str,
    commit_sha: str | None,
    file_path: str,
    start_line: int,
    end_line: int,
) -> str:
    """Format canonical citation `[owner/repo@short_sha:file_path#Lstart-Lend]`."""
    short_sha = (commit_sha or "HEAD")[:8]
    return f"[{repo_full_name}@{short_sha}:{file_path}#L{start_line}-L{end_line}]"


# ---------------------------------------------------------------------------
# 1. search_code
# ---------------------------------------------------------------------------


class SearchCodeInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    mode: Literal["hybrid", "vector", "lexical"] = "hybrid"
    top_k: int = Field(default=6, ge=1, le=20)
    file_path_prefix: str | None = Field(default=None, max_length=512)
    language: str | None = Field(default=None, max_length=32)
    symbol_name: str | None = Field(default=None, max_length=256)


def run_search_code(args: SearchCodeInput, ctx: ToolExecutionContext) -> ToolResult:
    """Run scoped hybrid/vector/lexical search over indexed repository chunks."""
    if ctx.retrieval_service is None:
        raise ServiceUnavailableError("Retrieval service is unavailable")

    filters = RetrievalFilters(
        repository_id=str(ctx.repository_id),
        branch_id=str(ctx.branch_id) if ctx.branch_id else None,
        branch_name=ctx.branch_name,
        language=args.language,
        file_path_prefix=args.file_path_prefix,
        symbol_name=args.symbol_name,
    )
    res = ctx.retrieval_service.search(
        args.query,
        mode=args.mode,
        top_k=args.top_k,
        rerank=True,
        char_budget=min(ctx.settings.retrieval_context_char_budget, 12000),
        filters=filters,
    )
    if not res.results:
        return ToolResult(
            tool_name="search_code",
            ok=True,
            output="No matching code or documentation chunks were found.",
            citations=[],
            metadata={"mode": args.mode, "count": 0},
        )

    cited_keys = {(c.file_path, c.start_line, c.end_line) for c in res.assembled.citations}
    displayed_items = (
        [
            item
            for item in res.results
            if (item.file_path, item.start_line, item.end_line) in cited_keys
        ]
        if cited_keys
        else res.results
    )
    lines: list[str] = []
    for item in displayed_items:
        cite = format_citation(
            repo_full_name=item.repo_full_name or ctx.repo_full_name,
            commit_sha=item.commit_sha or ctx.commit_sha,
            file_path=item.file_path,
            start_line=item.start_line,
            end_line=item.end_line,
        )
        numbered_body, _ = format_numbered_lines(
            redact_secrets(item.content), start_line=item.start_line
        )
        lines.append(f"### {cite} ({item.symbol_name}, {item.symbol_type}, score={item.score:.4f})")
        lines.append(numbered_body)
        lines.append("")

    return ToolResult(
        tool_name="search_code",
        ok=True,
        output="\n".join(lines).strip(),
        citations=list(res.assembled.citations),
        metadata={"mode": args.mode, "count": len(displayed_items), "cached": res.cached},
    )


# ---------------------------------------------------------------------------
# 2. read_file
# ---------------------------------------------------------------------------


class ReadFileInput(BaseModel):
    file_path: str = Field(min_length=1, max_length=1024)
    start_line: int = Field(default=1, ge=1)
    end_line: int = Field(default=200, ge=1)

    @field_validator("end_line")
    @classmethod
    def _cap_line_range(cls, value: int, info: object) -> int:
        start = getattr(info, "data", {}).get("start_line", 1)
        if value < start:
            raise ValueError("end_line must be >= start_line")
        if value - start + 1 > 400:
            return start + 399
        return value


def run_read_file(args: ReadFileInput, ctx: ToolExecutionContext) -> ToolResult:
    """Read a bounded line range from a repository file (workspace or indexed chunks)."""
    cleaned_path = args.file_path.strip().lstrip("/")
    rel_path = Path(cleaned_path)
    ignored, reason = should_ignore_path(
        rel_path, max_size_bytes=ctx.settings.ingestion_max_file_size_bytes
    )
    if ".git" in rel_path.parts or ignored:
        raise ValidationError(
            "Access to requested file is forbidden",
            details={"file_path": cleaned_path, "reason": reason or "git_internal"},
        )
    if rel_path.suffix.lower() in BINARY_EXTENSIONS:
        raise ValidationError("Binary files cannot be read", details={"file_path": cleaned_path})

    if ctx.repo_dir is not None and ctx.repo_dir.exists():
        safe_path = resolve_safe_repo_path(ctx.repo_dir, cleaned_path)
        if not safe_path.is_file():
            raise ValidationError("File does not exist", details={"file_path": cleaned_path})
        raw_lines = safe_path.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(raw_lines)
        start_idx = max(0, args.start_line - 1)
        end_idx = min(total_lines, args.end_line)
        selected = raw_lines[start_idx:end_idx]
        numbered = [f"{start_idx + i + 1}: {line}" for i, line in enumerate(selected)]
        actual_start = min(args.start_line, max(1, total_lines))
        actual_end = max(actual_start, start_idx + len(selected))
        cite = format_citation(
            repo_full_name=ctx.repo_full_name,
            commit_sha=ctx.commit_sha,
            file_path=cleaned_path,
            start_line=actual_start,
            end_line=actual_end,
        )
        citation_obj = ChunkCitation(
            chunk_id=f"file:{cleaned_path}:{actual_start}-{actual_end}",
            repository=ctx.repo_full_name,
            branch=ctx.branch_name,
            commit_sha=ctx.commit_sha or "HEAD",
            file_path=cleaned_path,
            symbol_name=Path(cleaned_path).name,
            symbol_type="file_slice",
            start_line=actual_start,
            end_line=actual_end,
            score=1.0,
        )
        return ToolResult(
            tool_name="read_file",
            ok=True,
            output=f"{cite}\n" + redact_secrets("\n".join(numbered)),
            citations=[citation_obj],
            metadata={
                "file_path": cleaned_path,
                "start_line": actual_start,
                "end_line": actual_end,
            },
        )

    # Fallback: reconstruct from indexed CodeChunk rows in PostgreSQL
    if ctx.db is None:
        raise ServiceUnavailableError("Neither repository workspace nor database is available")

    stmt = (
        select(CodeChunk)
        .where(
            CodeChunk.repository_id == ctx.repository_id,
            CodeChunk.file_path == cleaned_path,
        )
        .order_by(CodeChunk.start_line.asc(), CodeChunk.chunk_index.asc())
    )
    if ctx.branch_id is not None:
        stmt = stmt.where(CodeChunk.branch_id == ctx.branch_id)
    chunks = list(ctx.db.scalars(stmt).all())
    if not chunks:
        raise ValidationError(
            "File not found in indexed repository",
            details={"file_path": cleaned_path},
        )

    line_map: dict[int, str] = {}
    commit_sha = chunks[0].commit_sha
    for chunk in chunks:
        for offset, line in enumerate(chunk.content.splitlines()):
            ln = chunk.start_line + offset
            if args.start_line <= ln <= args.end_line and ln not in line_map:
                line_map[ln] = line

    if not line_map:
        return ToolResult(
            tool_name="read_file",
            ok=True,
            output=(
                f"No indexed lines found in {cleaned_path} for range "
                f"L{args.start_line}-L{args.end_line}."
            ),
            citations=[],
        )

    sorted_lines = sorted(line_map.items())
    actual_start = sorted_lines[0][0]
    actual_end = sorted_lines[-1][0]
    numbered = [f"{ln}: {txt}" for ln, txt in sorted_lines]
    cite = format_citation(
        repo_full_name=ctx.repo_full_name,
        commit_sha=commit_sha,
        file_path=cleaned_path,
        start_line=actual_start,
        end_line=actual_end,
    )
    citation_obj = ChunkCitation(
        chunk_id=str(chunks[0].id),
        repository=ctx.repo_full_name,
        branch=ctx.branch_name,
        commit_sha=commit_sha,
        file_path=cleaned_path,
        symbol_name=Path(cleaned_path).name,
        symbol_type="file_slice",
        start_line=actual_start,
        end_line=actual_end,
        score=1.0,
    )
    return ToolResult(
        tool_name="read_file",
        ok=True,
        output=f"{cite}\n" + redact_secrets("\n".join(numbered)),
        citations=[citation_obj],
        metadata={"file_path": cleaned_path, "start_line": actual_start, "end_line": actual_end},
    )


# ---------------------------------------------------------------------------
# 3. list_repository
# ---------------------------------------------------------------------------


class ListRepositoryInput(BaseModel):
    path_prefix: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=100, ge=1, le=500)


def run_list_repository(args: ListRepositoryInput, ctx: ToolExecutionContext) -> ToolResult:
    """List tracked/indexed repository files respecting ignore and secret rules."""
    prefix = (args.path_prefix or "").strip().lstrip("/").rstrip("/")
    entries: list[str] = []

    if ctx.repo_dir is not None and ctx.repo_dir.exists():
        root = ctx.repo_dir.resolve()
        for abs_path in sorted(root.rglob("*")):
            if not abs_path.is_file():
                continue
            rel = abs_path.relative_to(root)
            ignored, _ = should_ignore_path(
                rel, max_size_bytes=ctx.settings.ingestion_max_file_size_bytes
            )
            if ignored:
                continue
            rel_str = rel.as_posix()
            if prefix and rel_str != prefix and not rel_str.startswith(f"{prefix}/"):
                continue
            entries.append(rel_str)
            if len(entries) >= args.limit:
                break
    elif ctx.db is not None:
        stmt = select(IndexedFile.file_path).where(IndexedFile.repository_id == ctx.repository_id)
        if ctx.branch_id is not None:
            stmt = stmt.where(IndexedFile.branch_id == ctx.branch_id)
        stmt = stmt.order_by(IndexedFile.file_path.asc())
        for fp in ctx.db.scalars(stmt).all():
            if prefix and fp != prefix and not fp.startswith(f"{prefix}/"):
                continue
            entries.append(fp)
            if len(entries) >= args.limit:
                break
    else:
        raise ServiceUnavailableError("Neither repository workspace nor database is available")

    if not entries:
        return ToolResult(
            tool_name="list_repository",
            ok=True,
            output="No matching files found in repository.",
            metadata={"count": 0},
        )
    return ToolResult(
        tool_name="list_repository",
        ok=True,
        output="\n".join(entries),
        metadata={"count": len(entries), "path_prefix": prefix or None},
    )


# ---------------------------------------------------------------------------
# 4. get_git_history
# ---------------------------------------------------------------------------


class GetGitHistoryInput(BaseModel):
    branch: str | None = Field(default=None, max_length=256)
    file_path: str | None = Field(default=None, max_length=1024)
    limit: int = Field(default=10, ge=1, le=50)

    @field_validator("branch")
    @classmethod
    def _validate_ref(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or cleaned.startswith("-") or not _SAFE_GIT_REF_RE.match(cleaned):
            raise ValueError("Invalid git ref")
        return cleaned


def run_get_git_history(args: GetGitHistoryInput, ctx: ToolExecutionContext) -> ToolResult:
    """Inspect recent read-only commit metadata on a branch or file."""
    target_ref = args.branch or ctx.branch_name

    if ctx.repo_dir is not None and (ctx.repo_dir / ".git").exists():
        cmd = [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "log",
            f"--max-count={args.limit}",
            "--date=iso-strict",
            "--pretty=format:%H|%an|%ad|%s",
            target_ref,
        ]
        if args.file_path:
            cleaned = args.file_path.strip().lstrip("/")
            resolve_safe_repo_path(ctx.repo_dir, cleaned)
            cmd.extend(["--", cleaned])

        proc = subprocess.run(
            cmd,
            cwd=str(ctx.repo_dir),
            capture_output=True,
            text=True,
            timeout=ctx.settings.agent_tool_timeout_seconds,
            check=False,
        )
        if proc.returncode != 0:
            raise ValidationError(
                f"git log failed: {proc.stderr.strip() or proc.stdout.strip()}",
                details={"ref": target_ref},
            )
        output = redact_secrets(proc.stdout.strip() or "No commits found.")
        return ToolResult(
            tool_name="get_git_history",
            ok=True,
            output=output,
            metadata={"ref": target_ref, "limit": args.limit},
        )

    if ctx.db is not None:
        stmt = select(Branch).where(
            Branch.repository_id == ctx.repository_id,
            Branch.name == target_ref,
        )
        branch = ctx.db.scalar(stmt)
        if branch is None:
            return ToolResult(
                tool_name="get_git_history",
                ok=True,
                output=f"No local git checkout available; branch '{target_ref}' is not indexed.",
                metadata={"ref": target_ref},
            )
        sha = branch.head_commit_sha or "unknown"
        indexed_at = branch.last_indexed_at.isoformat() if branch.last_indexed_at else "unknown"
        return ToolResult(
            tool_name="get_git_history",
            ok=True,
            output=(
                f"Pinned branch: {branch.name}\n"
                f"Head commit SHA: {sha}\n"
                f"Last indexed at: {indexed_at}"
            ),
            metadata={"ref": target_ref, "commit_sha": sha},
        )

    raise ServiceUnavailableError("Neither git checkout nor database metadata is available")


# ---------------------------------------------------------------------------
# 5. search_web
# ---------------------------------------------------------------------------


class SearchWebInput(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    max_results: int = Field(default=5, ge=1, le=10)


def run_search_web(args: SearchWebInput, ctx: ToolExecutionContext) -> ToolResult:
    """Search external technical documentation over HTTPS when enabled."""
    if not ctx.settings.search_web_enabled:
        raise ValidationError(
            "search_web is disabled by configuration (SEARCH_WEB_ENABLED=false)",
            details={"tool": "search_web"},
        )

    url = f"https://api.duckduckgo.com/?q={quote_plus(args.query)}&format=json&no_html=1&skip_disambig=1"
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValidationError("search_web only allows https:// requests")

    try:
        if ctx.http_client is not None:
            resp = ctx.http_client.get(url)
        else:
            with httpx.Client(timeout=min(ctx.settings.agent_tool_timeout_seconds, 10.0)) as client:
                resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPError as exc:
        raise ServiceUnavailableError(f"search_web HTTP error: {exc}") from exc

    snippets: list[str] = []
    abstract = str(data.get("AbstractText") or "").strip()
    abstract_url = str(data.get("AbstractURL") or "").strip()
    if abstract:
        snippets.append(f"- [External Summary] {abstract} ({abstract_url})")

    for topic in data.get("RelatedTopics") or []:
        if len(snippets) >= args.max_results:
            break
        if isinstance(topic, dict) and topic.get("Text"):
            first_url = str(topic.get("FirstURL") or "")
            if first_url and not first_url.startswith("https://"):
                continue
            snippets.append(f"- {topic['Text']} ({first_url})")

    if not snippets:
        return ToolResult(
            tool_name="search_web",
            ok=True,
            output="No external web results found.",
            metadata={"count": 0},
        )
    return ToolResult(
        tool_name="search_web",
        ok=True,
        output=redact_secrets("\n".join(snippets[: args.max_results])),
        metadata={"count": len(snippets[: args.max_results])},
    )
