"""Approval-gated mutating tool registry with audit trail persistence (Milestone 6)."""

from __future__ import annotations

import dataclasses
import hashlib
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import sessionmaker

from difflore.core.errors import DiffloreError
from difflore.db.models import ActionApproval, ActionClass, AuditEvent, ToolExecution
from difflore.tools.base import (
    ToolExecutionContext,
    ToolResult,
    ToolSpec,
    redact_secrets,
    truncate_utf8,
)
from difflore.tools.mutating import (
    ApplyPatchInput,
    CreateBranchInput,
    GitCommitInput,
    GitDiffInput,
    OpenPullRequestInput,
    RunTestsInput,
    WriteFileInput,
    run_apply_patch,
    run_create_branch,
    run_git_commit,
    run_git_diff,
    run_open_pull_request,
    run_run_tests,
    run_write_file,
)

MutatingToolHandler = Callable[[Any, ToolExecutionContext], ToolResult]


class MutatingToolRegistry:
    """Registry that enforces explicit user approval and audit logging for mutating tools."""

    def __init__(self, *, max_output_bytes: int = 65536, default_timeout: float = 30.0) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._handlers: dict[str, MutatingToolHandler] = {}
        self._default_max_output_bytes = max_output_bytes
        self._default_timeout = default_timeout

    def register(self, spec: ToolSpec, handler: MutatingToolHandler) -> None:
        self._specs[spec.name] = spec
        self._handlers[spec.name] = handler

    def has_tool(self, name: str) -> bool:
        return name in self._specs

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    @staticmethod
    def _check_approval(
        spec: ToolSpec,
        ctx: ToolExecutionContext,
        raw_args: dict[str, Any],
    ) -> tuple[str, str] | None:
        """Return `(error_code, message)` if a mutating/external tool lacks valid approval."""
        if spec.action_class == ActionClass.READ_ONLY:
            return None
        if ctx.db is None:
            return (
                "approval_required",
                f"Tool '{spec.name}' ({spec.action_class.value}) requires a database session "
                "to verify persisted user approval (fail-closed).",
            )
        if ctx.approval_id is None or ctx.approved_by_user_id is None:
            return (
                "approval_required",
                f"Tool '{spec.name}' ({spec.action_class.value}) requires explicit user approval "
                "(approval_id and approved_by_user_id must be set).",
            )

        record = ctx.db.get(ActionApproval, ctx.approval_id)
        if record is None:
            return ("approval_required", f"Approval record '{ctx.approval_id}' not found.")
        if record.status != "approved":
            return (
                "approval_required",
                f"Approval record '{ctx.approval_id}' has status '{record.status}', "
                "not 'approved'.",
            )
        if record.expires_at is not None:
            exp = (
                record.expires_at
                if record.expires_at.tzinfo is not None
                else record.expires_at.replace(tzinfo=UTC)
            )
            if exp <= datetime.now(UTC):
                return ("approval_expired", f"Approval record '{ctx.approval_id}' has expired.")
        if record.workspace_id != ctx.workspace_id:
            return ("approval_mismatch", "Approval record does not match target workspace.")
        if record.repository_id != ctx.repository_id:
            return ("approval_mismatch", "Approval record does not match target repository.")
        if record.approved_by_user_id != ctx.approved_by_user_id:
            return ("approval_mismatch", "Approval record user mismatch.")
        if record.conversation_id is not None and ctx.conversation_id != record.conversation_id:
            return ("approval_mismatch", "Approval record conversation_id mismatch.")
        if (
            record.commit_sha is not None
            and ctx.commit_sha is not None
            and ctx.commit_sha != record.commit_sha
        ):
            return ("approval_mismatch", "Approval record commit_sha mismatch.")
        if ctx.working_branch and ctx.working_branch != record.working_branch:
            return ("approval_mismatch", "Working branch does not match approved working branch.")

        bundle = record.action_bundle_json or {}
        if spec.name == "create_branch":
            req_branch = str(raw_args.get("branch_name") or "").strip()
            if req_branch != record.working_branch:
                return (
                    "approval_mismatch",
                    f"Branch '{req_branch}' does not match approved '{record.working_branch}'.",
                )
        elif spec.name == "apply_patch":
            req_diff = str(raw_args.get("unified_diff") or "").strip()
            req_hash = hashlib.sha256(req_diff.encode("utf-8")).hexdigest() if req_diff else ""
            expected_hash = str(bundle.get("diff_sha256") or "")
            if expected_hash and req_hash != expected_hash:
                return ("approval_mismatch", "Patch diff does not match approved diff hash.")
            if not expected_hash and req_diff != (record.proposed_diff or "").strip():
                return ("approval_mismatch", "Patch diff does not match approved diff.")
        elif spec.name == "write_file":
            req_path = str(raw_args.get("file_path") or "").strip()
            if record.touched_files_json and req_path not in record.touched_files_json:
                return (
                    "approval_mismatch",
                    f"File '{req_path}' is not in the approved touched_files list.",
                )
        elif spec.name == "run_tests":
            req_cmd = str(raw_args.get("command") or "pytest -q").strip()
            expected_cmd = str(bundle.get("test_command") or "").strip()
            if expected_cmd and req_cmd != expected_cmd:
                return (
                    "approval_mismatch",
                    f"Test command '{req_cmd}' does not match approved '{expected_cmd}'.",
                )
        elif spec.name == "git_commit":
            req_msg = str(raw_args.get("message") or "").strip()
            expected_msg = str(bundle.get("commit_message") or "").strip()
            if expected_msg and req_msg != expected_msg:
                return (
                    "approval_mismatch",
                    "Commit message does not match approved commit message.",
                )
            req_files = raw_args.get("allowed_files")
            if req_files is not None and record.touched_files_json:
                approved_set = set(record.touched_files_json)
                if any(str(f) not in approved_set for f in req_files):
                    return (
                        "approval_mismatch",
                        "git_commit allowed_files contains paths outside approved touched_files.",
                    )
        elif spec.name == "open_pull_request":
            req_head = raw_args.get("head_branch")
            req_base = raw_args.get("base_branch")
            if req_head is not None and str(req_head).strip() != record.working_branch:
                return (
                    "approval_mismatch",
                    "PR head_branch does not match approved working branch.",
                )
            if req_base is not None and str(req_base).strip() != record.branch_name:
                return ("approval_mismatch", "PR base_branch does not match approved base branch.")

        return None

    def execute(
        self,
        tool_name: str,
        raw_args: dict[str, Any] | None,
        ctx: ToolExecutionContext,
        *,
        artifact_refs: list[str] | None = None,
    ) -> ToolResult:
        """Validate approval + inputs, execute tool, and record AuditEvent + ToolExecution."""
        started = time.monotonic()
        args_dict = raw_args or {}
        spec = self._specs.get(tool_name)
        if spec is None:
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="tool_not_permitted",
                error_message=f"Tool '{tool_name}' is not registered.",
            )
            self._record_audit(
                ctx, tool_name, ActionClass.MUTATING, args_dict, result, artifact_refs
            )
            return result

        approval_err = self._check_approval(spec, ctx, args_dict)
        if approval_err is not None:
            err_code, err_msg = approval_err
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code=err_code,
                error_message=err_msg,
            )
            self._record_audit(
                ctx,
                tool_name,
                spec.action_class,
                args_dict,
                result,
                artifact_refs,
                rejected=True,
            )
            return result

        try:
            validated: BaseModel = spec.input_model.model_validate(args_dict)
        except PydanticValidationError as exc:
            result = ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="invalid_tool_input",
                error_message=f"Invalid arguments for '{tool_name}': {exc.errors()}",
            )
            self._record_audit(ctx, tool_name, spec.action_class, args_dict, result, artifact_refs)
            return result

        handler = self._handlers[tool_name]
        max_bytes = min(spec.max_output_bytes, ctx.settings.pr_tool_max_output_bytes)

        def _run() -> ToolResult:
            if ctx.db is None:
                return handler(validated, ctx)
            local_session = sessionmaker(bind=ctx.db.get_bind(), future=True)()
            local_ctx = dataclasses.replace(ctx, db=local_session)
            try:
                res = handler(validated, local_ctx)
                if local_ctx.working_branch and not ctx.working_branch:
                    ctx.working_branch = local_ctx.working_branch
                return res
            finally:
                local_session.close()

        try:
            raw_result = _run()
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
            self._record_audit(
                ctx, tool_name, spec.action_class, validated.model_dump(), result, artifact_refs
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
            self._record_audit(
                ctx, tool_name, spec.action_class, validated.model_dump(), result, artifact_refs
            )
            return result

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
        self._record_audit(
            ctx, tool_name, spec.action_class, validated.model_dump(), result, artifact_refs
        )
        return result

    @staticmethod
    def _record_audit(
        ctx: ToolExecutionContext,
        tool_name: str,
        action_class: ActionClass,
        params: dict[str, Any],
        result: ToolResult,
        artifact_refs: list[str] | None,
        *,
        rejected: bool = False,
    ) -> None:
        if ctx.db is None:
            return
        sanitized_params = {
            k: redact_secrets(str(v))[:256] for k, v in params.items() if v is not None
        }
        outcome = "rejected" if rejected else ("succeeded" if result.ok else "failed")
        target_summary = redact_secrets(
            f"{ctx.repo_full_name}@{ctx.working_branch or ctx.branch_name}: "
            + ", ".join(f"{k}={v}" for k, v in list(sanitized_params.items())[:4])
        )[:1024]

        ctx.db.add(
            ToolExecution(
                request_id=ctx.request_id,
                workspace_id=ctx.workspace_id,
                user_id=ctx.user_id,
                repository_id=ctx.repository_id,
                conversation_id=ctx.conversation_id,
                tool_name=tool_name,
                action_class=action_class.value,
                status=outcome,
                duration_ms=result.duration_ms,
                params_summary=sanitized_params,
                outcome_summary=(
                    result.error_message if not result.ok else redact_secrets(result.output)[:512]
                ),
            )
        )
        ctx.db.add(
            AuditEvent(
                request_id=ctx.request_id,
                workspace_id=ctx.workspace_id,
                user_id=ctx.user_id,
                repository_id=ctx.repository_id,
                branch=ctx.working_branch or ctx.branch_name,
                commit_sha=ctx.commit_sha,
                conversation_id=ctx.conversation_id,
                tool_name=tool_name,
                action_class=action_class.value,
                approval_id=ctx.approval_id,
                approved_by_user_id=ctx.approved_by_user_id,
                target_summary=target_summary,
                outcome=outcome,
                artifact_refs=list(artifact_refs or []),
                duration_ms=result.duration_ms,
            )
        )
        ctx.db.commit()


def build_mutating_tool_registry() -> MutatingToolRegistry:
    """Build the Milestone 6 mutating tool registry with all 7 controlled tools."""
    registry = MutatingToolRegistry()
    specs_and_handlers: list[tuple[ToolSpec, MutatingToolHandler]] = [
        (
            ToolSpec(
                name="write_file",
                description="Write file contents inside the isolated working branch.",
                action_class=ActionClass.MUTATING,
                input_model=WriteFileInput,
                timeout_seconds=5.0,
                max_output_bytes=8192,
            ),
            run_write_file,
        ),
        (
            ToolSpec(
                name="apply_patch",
                description="Validate and apply a unified diff inside the isolated working branch.",
                action_class=ActionClass.MUTATING,
                input_model=ApplyPatchInput,
                timeout_seconds=10.0,
                max_output_bytes=16384,
            ),
            run_apply_patch,
        ),
        (
            ToolSpec(
                name="run_tests",
                description="Run an allowlisted test command in the isolated workspace.",
                action_class=ActionClass.MUTATING,
                input_model=RunTestsInput,
                timeout_seconds=30.0,
                max_output_bytes=65536,
            ),
            run_run_tests,
        ),
        (
            ToolSpec(
                name="git_diff",
                description="Inspect unified diff in the isolated workspace.",
                action_class=ActionClass.READ_ONLY,
                input_model=GitDiffInput,
                timeout_seconds=10.0,
                max_output_bytes=65536,
            ),
            run_git_diff,
        ),
        (
            ToolSpec(
                name="create_branch",
                description="Create and check out a new working branch.",
                action_class=ActionClass.MUTATING,
                input_model=CreateBranchInput,
                timeout_seconds=10.0,
                max_output_bytes=4096,
            ),
            run_create_branch,
        ),
        (
            ToolSpec(
                name="git_commit",
                description="Stage and commit changes on the isolated working branch.",
                action_class=ActionClass.MUTATING,
                input_model=GitCommitInput,
                timeout_seconds=10.0,
                max_output_bytes=4096,
            ),
            run_git_commit,
        ),
        (
            ToolSpec(
                name="open_pull_request",
                description="Push working branch and open a GitHub pull request.",
                action_class=ActionClass.EXTERNAL_SIDE_EFFECT,
                input_model=OpenPullRequestInput,
                timeout_seconds=30.0,
                max_output_bytes=8192,
            ),
            run_open_pull_request,
        ),
    ]
    for spec, handler in specs_and_handlers:
        registry.register(spec, handler)
    return registry
