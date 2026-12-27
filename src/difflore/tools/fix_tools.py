"""Read-only repository tools for test discovery, targeted test selection, and log retrieval."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select

from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.db.models import ActionClass, IndexedFile, IndexingJob
from difflore.rag.filters import is_test_file, should_ignore_path
from difflore.storage.local import LocalArtifactStorage
from difflore.tools.base import ToolExecutionContext, ToolResult, ToolSpec, redact_secrets
from difflore.tools.registry import ReadOnlyToolRegistry, build_readonly_tool_registry

_NON_TEST_FILENAMES = {"__init__.py", "conftest.py", ".gitkeep"}
_TEST_CODE_EXTENSIONS = {".py", ".js", ".ts", ".jsx", ".tsx"}


def _is_runnable_test_file(rel: Path) -> bool:
    if not is_test_file(rel):
        return False
    lower_name = rel.name.lower()
    if lower_name in _NON_TEST_FILENAMES:
        return False
    return rel.suffix.lower() in _TEST_CODE_EXTENSIONS


def _collect_test_files(ctx: ToolExecutionContext, *, limit: int = 500) -> list[str]:
    files: list[str] = []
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
            if _is_runnable_test_file(rel):
                files.append(rel.as_posix())
                if len(files) >= limit:
                    break
        return files

    if ctx.db is not None:
        stmt = select(IndexedFile.file_path).where(IndexedFile.repository_id == ctx.repository_id)
        if ctx.branch_id is not None:
            stmt = stmt.where(IndexedFile.branch_id == ctx.branch_id)
        stmt = stmt.order_by(IndexedFile.file_path.asc())
        for fp in ctx.db.scalars(stmt).all():
            if _is_runnable_test_file(Path(fp)):
                files.append(fp)
                if len(files) >= limit:
                    break
        return files

    raise ServiceUnavailableError("Neither repository workspace nor database is available")


class DiscoverTestsInput(BaseModel):
    path_prefix: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=100, ge=1, le=500)


def run_discover_tests(args: DiscoverTestsInput, ctx: ToolExecutionContext) -> ToolResult:
    """Discover test files in the repository (read-only)."""
    prefix = (args.path_prefix or "").strip().lstrip("/").rstrip("/")
    all_tests = _collect_test_files(ctx, limit=500)
    filtered = [
        fp for fp in all_tests if not prefix or fp == prefix or fp.startswith(f"{prefix}/")
    ][: args.limit]
    if not filtered:
        return ToolResult(
            tool_name="discover_tests",
            ok=True,
            output="No test files discovered.",
            metadata={"count": 0, "files": []},
        )
    return ToolResult(
        tool_name="discover_tests",
        ok=True,
        output="\n".join(filtered),
        metadata={"count": len(filtered), "files": filtered},
    )


class SelectTestsInput(BaseModel):
    candidate_files: list[str] = Field(default_factory=list, max_length=20)
    candidate_symbols: list[str] = Field(default_factory=list, max_length=30)
    query: str = Field(default="", max_length=500)
    max_tests: int = Field(default=5, ge=1, le=20)


def run_select_tests(args: SelectTestsInput, ctx: ToolExecutionContext) -> ToolResult:
    """Select and rank relevant test files for a failure diagnosis (read-only)."""
    test_files = _collect_test_files(ctx, limit=500)
    if not test_files:
        return ToolResult(
            tool_name="select_tests",
            ok=True,
            output="No test files found in repository.",
            metadata={"selected": [], "recommended_command": None},
        )

    stems = {Path(f).stem.lower().removeprefix("test_") for f in args.candidate_files if f.strip()}
    symbols = {s.lower() for s in args.candidate_symbols if len(s) >= 3}
    query_tokens = {tok.lower() for tok in args.query.replace("/", " ").split() if len(tok) >= 3}

    scored: list[tuple[int, str]] = []
    for tf in test_files:
        tf_low = tf.lower()
        score = 0
        for stem in stems:
            if stem and stem in tf_low:
                score += 5
        for sym in symbols:
            if sym in tf_low:
                score += 3
        for tok in query_tokens:
            if tok in tf_low:
                score += 1
        scored.append((score, tf))

    scored.sort(key=lambda item: (-item[0], item[1]))
    matched = [fp for sc, fp in scored if sc > 0][: args.max_tests]
    if not matched:
        matched = [fp for _, fp in scored[: min(3, args.max_tests)]]

    py_tests = [fp for fp in matched if fp.endswith(".py")]
    recommended_cmd = (
        f"pytest {' '.join(py_tests)}" if py_tests else f"npm test -- {' '.join(matched)}"
    )
    return ToolResult(
        tool_name="select_tests",
        ok=True,
        output="Selected tests:\n"
        + "\n".join(f"- {fp}" for fp in matched)
        + f"\n\nSuggested command: {recommended_cmd}",
        metadata={"selected": matched, "recommended_command": recommended_cmd},
    )


class GetTestLogsInput(BaseModel):
    artifact_ref: str | None = Field(default=None, max_length=512)
    limit: int = Field(default=5, ge=1, le=20)


def run_get_test_logs(args: GetTestLogsInput, ctx: ToolExecutionContext) -> ToolResult:
    """Retrieve stored test/job log artifacts scoped to the repository (read-only)."""
    storage = LocalArtifactStorage(ctx.settings.artifact_storage_path)

    if args.artifact_ref:
        ref = args.artifact_ref.strip().lstrip("/")
        if ".." in Path(ref).parts:
            raise ValidationError("Invalid artifact_ref", details={"artifact_ref": ref})
        if ctx.db is None:
            raise ServiceUnavailableError(
                "Database session is required to verify repository artifact ownership"
            )
        job = ctx.db.scalar(
            select(IndexingJob).where(
                IndexingJob.repository_id == ctx.repository_id,
                IndexingJob.artifact_ref == ref,
            )
        )
        if job is None:
            raise ValidationError(
                "Artifact not found for this repository",
                details={"artifact_ref": ref},
            )
        try:
            content = storage.read_bytes(ref).decode("utf-8", errors="replace")
        except FileNotFoundError as exc:
            raise ValidationError(
                "Artifact file does not exist", details={"artifact_ref": ref}
            ) from exc
        return ToolResult(
            tool_name="get_test_logs",
            ok=True,
            output=redact_secrets(content),
            metadata={"artifact_ref": ref},
        )

    if ctx.db is not None:
        jobs = list(
            ctx.db.scalars(
                select(IndexingJob)
                .where(
                    IndexingJob.repository_id == ctx.repository_id,
                    IndexingJob.artifact_ref.is_not(None),
                )
                .order_by(IndexingJob.created_at.desc())
                .limit(args.limit)
            ).all()
        )
        refs = [j.artifact_ref for j in jobs if j.artifact_ref]
        if not refs:
            return ToolResult(
                tool_name="get_test_logs",
                ok=True,
                output="No stored log artifacts found for this repository.",
                metadata={"artifact_refs": []},
            )
        return ToolResult(
            tool_name="get_test_logs",
            ok=True,
            output="Available repository artifacts:\n" + "\n".join(f"- {r}" for r in refs),
            metadata={"artifact_refs": refs},
        )

    return ToolResult(
        tool_name="get_test_logs",
        ok=True,
        output="No database session available to list repository log artifacts.",
        metadata={"artifact_refs": []},
    )


def build_fix_tool_registry(
    *,
    max_output_bytes: int = 32768,
    default_timeout: float = 5.0,
) -> ReadOnlyToolRegistry:
    """Create read-only tool registry for `/fix` proposal mode."""
    registry = build_readonly_tool_registry(
        max_output_bytes=max_output_bytes,
        default_timeout=default_timeout,
    )
    registry.register(
        ToolSpec(
            name="discover_tests",
            description="Discover test files in the repository (read-only).",
            action_class=ActionClass.READ_ONLY,
            input_model=DiscoverTestsInput,
            timeout_seconds=3.0,
            max_output_bytes=max_output_bytes,
        ),
        run_discover_tests,
    )
    registry.register(
        ToolSpec(
            name="select_tests",
            description="Select relevant test files for a failure diagnosis (read-only).",
            action_class=ActionClass.READ_ONLY,
            input_model=SelectTestsInput,
            timeout_seconds=3.0,
            max_output_bytes=max_output_bytes,
        ),
        run_select_tests,
    )
    registry.register(
        ToolSpec(
            name="get_test_logs",
            description="Retrieve stored repository test or job log artifacts (read-only).",
            action_class=ActionClass.READ_ONLY,
            input_model=GetTestLogsInput,
            timeout_seconds=3.0,
            max_output_bytes=max_output_bytes,
        ),
        run_get_test_logs,
    )
    return registry
