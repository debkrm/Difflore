"""Read-only tool registry with validation, timeouts, output caps, and audit logging."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import sessionmaker

from difflore.core.errors import DiffloreError
from difflore.db.models import ActionClass, ToolExecution
from difflore.tools.base import (
    ToolExecutionContext,
    ToolResult,
    ToolSpec,
    redact_secrets,
    truncate_utf8,
)
from difflore.tools.readonly import (
    GetGitHistoryInput,
    ListRepositoryInput,
    ReadFileInput,
    SearchCodeInput,
    SearchWebInput,
    run_get_git_history,
    run_list_repository,
    run_read_file,
    run_search_code,
    run_search_web,
)

ToolHandler = Callable[[Any, ToolExecutionContext], ToolResult]


class ReadOnlyToolRegistry:
    """Registry that permits only read-only tools and enforces safety limits."""

    def __init__(self, *, max_output_bytes: int = 32768, default_timeout: float = 5.0) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._handlers: dict[str, ToolHandler] = {}
        self._default_max_output_bytes = max_output_bytes
        self._default_timeout = default_timeout

    def register(self, spec: ToolSpec, handler: ToolHandler) -> None:
        if spec.action_class != ActionClass.READ_ONLY:
            raise ValueError(f"Only READ_ONLY tools may be registered here: {spec.name}")
        self._specs[spec.name] = spec
        self._handlers[spec.name] = handler

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def has_tool(self, name: str) -> bool:
        return name in self._specs

    def schemas_prompt(self) -> str:
        """Render concise tool schemas for the agent system prompt."""
        lines: list[str] = []
        for spec in self._specs.values():
            schema = spec.input_model.model_json_schema()
            props = schema.get("properties", {})
            required = set(schema.get("required", []))
            arg_desc = ", ".join(
                f"{k}{'*' if k in required else ''}: {v.get('type', 'any')}"
                for k, v in props.items()
            )
            lines.append(f"- {spec.name}({arg_desc}): {spec.description}")
        return "\n".join(lines)

    def execute(
        self,
        tool_name: str,
        raw_args: dict[str, Any] | None,
        ctx: ToolExecutionContext,
    ) -> ToolResult:
        """Validate, execute with timeout + size cap, and record ToolExecution telemetry."""
        started = time.monotonic()
        spec = self._specs.get(tool_name)
        if spec is None:
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="tool_not_permitted",
                error_message=f"Tool '{tool_name}' is not registered as a read-only tool.",
            )
            self._persist_telemetry(ctx, tool_name, ActionClass.READ_ONLY, raw_args or {}, result)
            return result

        try:
            validated: BaseModel = spec.input_model.model_validate(raw_args or {})
        except PydanticValidationError as exc:
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="invalid_tool_input",
                error_message=f"Invalid arguments for '{tool_name}': {exc.errors()}",
            )
            self._persist_telemetry(ctx, tool_name, spec.action_class, raw_args or {}, result)
            return result

        handler = self._handlers[tool_name]
        timeout = min(spec.timeout_seconds, ctx.settings.agent_tool_timeout_seconds)
        max_bytes = min(spec.max_output_bytes, ctx.settings.agent_tool_max_output_bytes)

        def _run_with_isolated_db() -> ToolResult:
            if ctx.db is None:
                return handler(validated, ctx)
            local_session = sessionmaker(bind=ctx.db.get_bind(), future=True)()
            local_ctx = dataclasses.replace(ctx, db=local_session)
            try:
                return handler(validated, local_ctx)
            finally:
                local_session.close()

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = pool.submit(_run_with_isolated_db)
        try:
            raw_result = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="tool_timeout",
                error_message=f"Tool '{tool_name}' timed out after {timeout}s.",
                duration_ms=duration_ms,
            )
            self._persist_telemetry(
                ctx, tool_name, spec.action_class, validated.model_dump(), result
            )
            return result
        except DiffloreError as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code=exc.error_code,
                error_message=exc.message,
                duration_ms=duration_ms,
            )
            self._persist_telemetry(
                ctx, tool_name, spec.action_class, validated.model_dump(), result
            )
            return result
        except Exception as exc:  # noqa: BLE001
            duration_ms = int((time.monotonic() - started) * 1000)
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="tool_execution_error",
                error_message=str(exc),
                duration_ms=duration_ms,
            )
            self._persist_telemetry(
                ctx, tool_name, spec.action_class, validated.model_dump(), result
            )
            return result
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        duration_ms = int((time.monotonic() - started) * 1000)
        capped_output, was_truncated = truncate_utf8(raw_result.output, max_bytes)
        result = ToolResult(
            tool_name=tool_name,
            ok=raw_result.ok,
            output=capped_output,
            error_code=raw_result.error_code,
            error_message=raw_result.error_message,
            duration_ms=duration_ms,
            truncated=was_truncated or raw_result.truncated,
            citations=raw_result.citations,
            metadata=raw_result.metadata,
        )
        self._persist_telemetry(ctx, tool_name, spec.action_class, validated.model_dump(), result)
        return result

    @staticmethod
    def _persist_telemetry(
        ctx: ToolExecutionContext,
        tool_name: str,
        action_class: ActionClass,
        params: dict[str, Any],
        result: ToolResult,
    ) -> None:
        if ctx.db is None:
            return
        sanitized_params = {
            k: redact_secrets(str(v))[:256] for k, v in params.items() if v is not None
        }
        record = ToolExecution(
            request_id=ctx.request_id,
            workspace_id=ctx.workspace_id,
            user_id=ctx.user_id,
            repository_id=ctx.repository_id,
            conversation_id=ctx.conversation_id,
            tool_name=tool_name,
            action_class=action_class.value,
            status="succeeded" if result.ok else "failed",
            duration_ms=result.duration_ms,
            params_summary=sanitized_params,
            outcome_summary=redact_secrets(
                result.error_message
                or f"ok={result.ok}, bytes={len(result.output.encode('utf-8'))}"
            )[:512],
        )
        ctx.db.add(record)
        ctx.db.flush()


def build_readonly_tool_registry(
    *,
    max_output_bytes: int = 32768,
    default_timeout: float = 5.0,
) -> ReadOnlyToolRegistry:
    """Create the default Milestone 4 read-only tool registry."""
    registry = ReadOnlyToolRegistry(
        max_output_bytes=max_output_bytes,
        default_timeout=default_timeout,
    )
    registry.register(
        ToolSpec(
            name="search_code",
            description="Hybrid vector + BM25 search over indexed repository chunks.",
            action_class=ActionClass.READ_ONLY,
            input_model=SearchCodeInput,
            timeout_seconds=5.0,
            max_output_bytes=max_output_bytes,
        ),
        run_search_code,
    )
    registry.register(
        ToolSpec(
            name="read_file",
            description="Read a bounded line range from an indexed or workspace file.",
            action_class=ActionClass.READ_ONLY,
            input_model=ReadFileInput,
            timeout_seconds=3.0,
            max_output_bytes=max_output_bytes,
        ),
        run_read_file,
    )
    registry.register(
        ToolSpec(
            name="list_repository",
            description="List tracked/indexed files in the repository.",
            action_class=ActionClass.READ_ONLY,
            input_model=ListRepositoryInput,
            timeout_seconds=3.0,
            max_output_bytes=max_output_bytes,
        ),
        run_list_repository,
    )
    registry.register(
        ToolSpec(
            name="get_git_history",
            description="Inspect recent commits and branch metadata (read-only).",
            action_class=ActionClass.READ_ONLY,
            input_model=GetGitHistoryInput,
            timeout_seconds=5.0,
            max_output_bytes=max_output_bytes,
        ),
        run_get_git_history,
    )
    registry.register(
        ToolSpec(
            name="search_web",
            description="Search external HTTPS technical docs when enabled.",
            action_class=ActionClass.READ_ONLY,
            input_model=SearchWebInput,
            timeout_seconds=10.0,
            max_output_bytes=max_output_bytes,
        ),
        run_search_web,
    )
    return registry
