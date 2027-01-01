"""Difflore MCP tool server (JSON-RPC 2.0 over HTTP and stdio)."""

from __future__ import annotations

import dataclasses
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.core.config import Settings, get_settings
from difflore.core.errors import AuthorizationError, DiffloreError, ValidationError
from difflore.core.redis_client import CacheStore, get_redis_client
from difflore.db.models import ActionApproval, ActionClass, AuditEvent, Repository
from difflore.db.session import get_session_factory
from difflore.integrations.github_mcp import (
    GitHubMcpAdapter,
    build_github_mcp_tool_specs,
    execute_github_mcp_tool,
)
from difflore.mcp.auth import (
    McpAuthenticator,
    McpPrincipal,
    authorize_mcp_tool_call,
    resolve_scoped_repository,
)
from difflore.mcp.resources import (
    list_resource_templates,
    list_workspace_resources,
    read_mcp_resource,
)
from difflore.mcp.schemas import (
    JsonRpcError,
    JsonRpcRequest,
    JsonRpcResponse,
    McpToolAnnotations,
    McpToolSchema,
)
from difflore.pr.github import GitHubClient
from difflore.pr.workspace import TaskGitWorkspace
from difflore.rag.embeddings import create_embedding_adapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.tools.base import ToolExecutionContext, ToolResult, ToolSpec
from difflore.tools.mutating_registry import MutatingToolRegistry, build_mutating_tool_registry
from difflore.tools.registry import ReadOnlyToolRegistry, build_readonly_tool_registry


def _augment_input_schema(spec: ToolSpec, *, is_github: bool = False) -> dict[str, Any]:
    """Build stable MCP JSON Schema for a Difflore or GitHub tool."""
    schema = spec.input_model.model_json_schema()
    props = dict(schema.get("properties", {}))
    required = list(schema.get("required", []))

    if not is_github and "repository" not in props:
        props["repository"] = {
            "type": "string",
            "description": (
                "Target repository in 'owner/name' format "
                "(optional if workspace has one repository)."
            ),
        }
    if not is_github and "branch" not in props:
        props["branch"] = {
            "type": "string",
            "description": "Target branch name (defaults to repository default_branch).",
        }
    if spec.action_class != ActionClass.READ_ONLY and "approval_id" not in props:
        props["approval_id"] = {
            "type": "string",
            "description": (
                "Persisted ActionApproval UUID required before executing "
                "mutating or external side-effect tools."
            ),
        }

    schema["properties"] = props
    if required:
        schema["required"] = required
    return schema


class DiffloreMcpServer:
    """MCP server exposing approved Difflore tools, resources, and GitHub MCP tools."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        db: Session | None = None,
        retrieval_service: RetrievalService | None = None,
        github_adapter: GitHubMcpAdapter | None = None,
        readonly_registry: ReadOnlyToolRegistry | None = None,
        mutating_registry: MutatingToolRegistry | None = None,
        authenticator: McpAuthenticator | None = None,
        repo_dirs: dict[str, Path] | None = None,
        clone_urls: dict[str, str] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._db = db
        self._retrieval_service = retrieval_service
        self._repo_dirs = repo_dirs or {}
        self._clone_urls = clone_urls or {}
        self._authenticator = authenticator or McpAuthenticator(self._settings)
        self._readonly = readonly_registry or build_readonly_tool_registry(
            max_output_bytes=self._settings.agent_tool_max_output_bytes,
            default_timeout=self._settings.agent_tool_timeout_seconds,
        )
        self._mutating = mutating_registry or build_mutating_tool_registry()
        if github_adapter is not None:
            self._github = github_adapter
        else:
            token = (
                self._settings.github_token.get_secret_value()
                if self._settings.github_token
                else None
            )
            self._github = GitHubMcpAdapter(
                token=token,
                api_base_url=self._settings.github_api_base_url,
                external_mcp_url=self._settings.mcp_github_external_url,
            )

        self._github_specs: dict[str, ToolSpec] = {}
        if self._settings.mcp_github_enabled:
            self._register_github_tools()

    def _register_github_tools(self) -> None:
        for spec in build_github_mcp_tool_specs():
            self._github_specs[spec.name] = spec

            def _make_handler(name: str):
                def _handler(validated: BaseModel, ctx: ToolExecutionContext) -> ToolResult:
                    return execute_github_mcp_tool(name, validated, ctx, self._github)

                return _handler

            handler = _make_handler(spec.name)
            if spec.action_class == ActionClass.READ_ONLY:
                if not self._readonly.has_tool(spec.name):
                    self._readonly.register(spec, handler)
            else:
                if not self._mutating.has_tool(spec.name):
                    self._mutating.register(spec, handler)

    def authenticate(self, bearer_token: str | None) -> McpPrincipal:
        return self._authenticator.authenticate(bearer_token, db=self._db)

    def list_tools(self, principal: McpPrincipal) -> list[McpToolSchema]:
        """List MCP tools visible to `principal`."""
        tools: list[McpToolSchema] = []
        seen: set[str] = set()

        for spec in self._readonly.list_specs():
            if spec.name == "search_web" and not self._settings.search_web_enabled:
                continue
            seen.add(spec.name)
            is_gh = spec.name in self._github_specs
            tools.append(
                McpToolSchema(
                    name=spec.name,
                    description=spec.description,
                    inputSchema=_augment_input_schema(spec, is_github=is_gh),
                    annotations=McpToolAnnotations(
                        readOnlyHint=True,
                        destructiveHint=False,
                        idempotentHint=True,
                        openWorldHint=is_gh or spec.name == "search_web",
                    ),
                )
            )

        for spec in self._mutating.list_specs():
            if spec.name in seen:
                continue
            seen.add(spec.name)
            is_gh = spec.name in self._github_specs
            is_ro = spec.action_class == ActionClass.READ_ONLY
            tools.append(
                McpToolSchema(
                    name=spec.name,
                    description=spec.description,
                    inputSchema=_augment_input_schema(spec, is_github=is_gh),
                    annotations=McpToolAnnotations(
                        readOnlyHint=is_ro,
                        destructiveHint=not is_ro,
                        idempotentHint=is_ro,
                        openWorldHint=is_gh or spec.name == "open_pull_request",
                    ),
                )
            )
        return tools

    def handle_request(
        self,
        raw_request: dict[str, Any],
        *,
        bearer_token: str | None,
    ) -> JsonRpcResponse | None:
        """Process a single JSON-RPC 2.0 MCP request."""
        try:
            req = JsonRpcRequest.model_validate(raw_request)
        except PydanticValidationError as exc:
            return JsonRpcResponse(
                id=raw_request.get("id") if isinstance(raw_request, dict) else None,
                error=JsonRpcError(
                    code=-32600,
                    message="Invalid JSON-RPC request",
                    data={"errors": exc.errors()},
                ),
            )

        if req.method == "notifications/initialized":
            return None

        try:
            principal = self.authenticate(bearer_token)
        except AuthorizationError as exc:
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(code=-32001, message=exc.message, data={"code": exc.error_code}),
            )

        try:
            result = self._dispatch(req.method, req.params, principal)
            return JsonRpcResponse(id=req.id, result=result)
        except DiffloreError as exc:
            rpc_code = -32003 if isinstance(exc, AuthorizationError) else -32602
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(
                    code=rpc_code,
                    message=exc.message,
                    data={"code": exc.error_code, **exc.details},
                ),
            )
        except Exception as exc:  # noqa: BLE001
            return JsonRpcResponse(
                id=req.id,
                error=JsonRpcError(code=-32603, message=f"Internal MCP error: {exc}"),
            )

    def _dispatch(
        self,
        method: str,
        params: dict[str, Any],
        principal: McpPrincipal,
    ) -> dict[str, Any]:
        if method == "ping":
            return {}

        if method == "initialize":
            return {
                "protocolVersion": self._settings.mcp_protocol_version,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {
                    "name": self._settings.mcp_server_name,
                    "version": self._settings.mcp_server_version,
                },
            }

        if method == "tools/list":
            return {"tools": [t.model_dump() for t in self.list_tools(principal)]}

        if method == "tools/call":
            tool_name = str(params.get("name") or "").strip()
            arguments = dict(params.get("arguments") or {})
            if not tool_name:
                raise ValidationError("tools/call requires params.name")
            return self._call_tool(tool_name, arguments, principal)

        if method in {"resources/list", "resources/templates/list", "resources/read"}:
            try:
                authorize_mcp_tool_call(
                    principal, action_class=ActionClass.READ_ONLY, tool_name=method
                )
            except AuthorizationError as exc:
                self._record_mcp_audit(
                    principal,
                    tool_name=method,
                    audit_tool_name=f"mcp.{method}",
                    action_class=ActionClass.READ_ONLY,
                    repository_id=None,
                    request_id=f"mcp-res-{uuid.uuid4().hex[:12]}",
                    ok=False,
                    error_code=exc.error_code,
                )
                raise

        if method == "resources/list":
            if self._db is None:
                return {"resources": []}
            return {
                "resources": [r.model_dump() for r in list_workspace_resources(self._db, principal)]
            }

        if method == "resources/templates/list":
            return {"resourceTemplates": [t.model_dump() for t in list_resource_templates()]}

        if method == "resources/read":
            uri = str(params.get("uri") or "").strip()
            if not uri:
                raise ValidationError("resources/read requires params.uri")
            if self._db is None:
                raise ValidationError("Database session is required to read MCP resources")
            content = read_mcp_resource(self._db, principal, uri)
            return {"contents": [content.model_dump()]}

        raise ValidationError(f"Unsupported MCP method '{method}'")

    def _resolve_repo_for_tool(
        self,
        principal: McpPrincipal,
        raw_repo: str | None,
    ) -> Repository | None:
        if self._db is None:
            return None
        if raw_repo:
            return resolve_scoped_repository(self._db, principal, raw_repo)
        repos = (
            self._db.execute(
                select(Repository).where(Repository.workspace_id == principal.workspace_id)
            )
            .scalars()
            .all()
        )
        if len(repos) == 1:
            return repos[0]
        if len(repos) == 0:
            raise ValidationError("No repositories registered in the authenticated workspace.")
        raise ValidationError(
            "Multiple repositories exist in this workspace; specify 'repository' in arguments."
        )

    def _record_mcp_audit(
        self,
        principal: McpPrincipal,
        *,
        tool_name: str,
        action_class: ActionClass,
        repository_id: uuid.UUID | None,
        request_id: str,
        ok: bool,
        error_code: str | None = None,
        approval_id: uuid.UUID | None = None,
        approved_by_user_id: uuid.UUID | None = None,
        audit_tool_name: str | None = None,
    ) -> None:
        if self._db is None:
            return
        self._db.add(
            AuditEvent(
                request_id=request_id,
                workspace_id=principal.workspace_id,
                user_id=principal.user_id,
                repository_id=repository_id,
                tool_name=audit_tool_name or f"mcp:{tool_name}",
                action_class=action_class.value,
                approval_id=approval_id,
                approved_by_user_id=approved_by_user_id,
                target_summary=f"mcp:{principal.subject} token={principal.token_id}",
                outcome="succeeded" if ok else f"failed:{error_code or 'error'}",
            )
        )
        self._db.commit()

    def _get_or_create_task_workspace(
        self,
        *,
        approval: ActionApproval,
        clone_url: str,
        base_branch: str,
        create_branch: bool,
    ) -> TaskGitWorkspace:
        """Provision or reuse an isolated, tenant-bound per-approval workspace."""
        ws_dir = (
            Path(self._settings.artifact_storage_path)
            / "mcp_workspaces"
            / str(approval.workspace_id)
            / str(approval.id)
        )
        meta_path = ws_dir.with_suffix(".meta.json")
        expected_meta = {
            "approval_id": str(approval.id),
            "workspace_id": str(approval.workspace_id),
            "repository_id": str(approval.repository_id),
        }
        task_ws = TaskGitWorkspace(
            clone_url,
            base_branch=base_branch,
            timeout_seconds=self._settings.ingestion_clone_timeout_seconds,
            allow_local=self._settings.ingestion_allow_local_clone,
        )
        if (ws_dir / ".git").exists():
            if not meta_path.exists():
                raise AuthorizationError("Persisted MCP workspace is missing ownership metadata.")
            try:
                actual_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise AuthorizationError("Persisted MCP workspace metadata is invalid.") from exc
            if actual_meta != expected_meta:
                raise AuthorizationError(
                    "Persisted MCP workspace does not match approval, workspace, or repository."
                )
            task_ws.repo_dir = ws_dir
            if approval.working_branch:
                task_ws.working_branch = approval.working_branch
            return task_ws

        ws_dir.parent.mkdir(parents=True, exist_ok=True)
        task_ws._run_git(
            ["clone", "--depth", "1", "--branch", base_branch, task_ws.clone_url, str(ws_dir)]
        )
        task_ws.repo_dir = ws_dir
        if create_branch and approval.working_branch:
            task_ws.create_working_branch(approval.working_branch)
        meta_path.write_text(json.dumps(expected_meta, indent=2), encoding="utf-8")
        return task_ws

    def _call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        principal: McpPrincipal,
    ) -> dict[str, Any]:
        request_id = f"mcp-{uuid.uuid4().hex[:12]}"
        spec = self._find_tool_spec(tool_name)
        if spec is None:
            self._record_mcp_audit(
                principal,
                tool_name=tool_name,
                action_class=ActionClass.READ_ONLY,
                repository_id=None,
                request_id=request_id,
                ok=False,
                error_code="tool_not_found",
            )
            return {
                "content": [{"type": "text", "text": f"Unknown or disabled MCP tool: {tool_name}"}],
                "isError": True,
            }

        try:
            authorize_mcp_tool_call(principal, action_class=spec.action_class, tool_name=tool_name)
        except AuthorizationError as exc:
            self._record_mcp_audit(
                principal,
                tool_name=tool_name,
                action_class=spec.action_class,
                repository_id=None,
                request_id=request_id,
                ok=False,
                error_code=exc.error_code,
            )
            raise

        is_github = tool_name in self._github_specs
        raw_repo = arguments.get("repository")
        raw_branch = (
            arguments.pop("branch", None)
            if (not is_github and "branch" not in spec.input_model.model_fields)
            else arguments.get("branch")
        )
        raw_approval_id = arguments.pop("approval_id", None)
        if not is_github and "repository" not in spec.input_model.model_fields:
            arguments.pop("repository", None)

        repo: Repository | None = None
        approval_uuid: uuid.UUID | None = None
        approval_rec: ActionApproval | None = None
        try:
            if self._db is not None:
                repo = self._resolve_repo_for_tool(
                    principal, str(raw_repo) if raw_repo is not None else None
                )

            if spec.action_class != ActionClass.READ_ONLY and principal.user_id is None:
                raise AuthorizationError(
                    "MCP mutating or external side-effect tools require a token bound to a user_id."
                )

            if raw_approval_id is not None:
                try:
                    approval_uuid = uuid.UUID(str(raw_approval_id))
                except ValueError as exc:
                    raise ValidationError("approval_id must be a valid UUID") from exc
                if self._db is not None:
                    approval_rec = self._db.get(ActionApproval, approval_uuid)
                    if approval_rec is None:
                        raise AuthorizationError(f"Approval record '{approval_uuid}' not found.")
                    if approval_rec.workspace_id != principal.workspace_id:
                        raise AuthorizationError(
                            "Approval does not belong to the authenticated workspace."
                        )
                    if repo is not None and approval_rec.repository_id != repo.id:
                        raise AuthorizationError("Approval does not match the target repository.")
                    if approval_rec.status != "approved":
                        raise AuthorizationError(
                            f"Approval record '{approval_uuid}' has status '{approval_rec.status}',"
                            " not 'approved'."
                        )
                    if approval_rec.expires_at is not None:
                        exp = (
                            approval_rec.expires_at
                            if approval_rec.expires_at.tzinfo is not None
                            else approval_rec.expires_at.replace(tzinfo=UTC)
                        )
                        if datetime.now(UTC) > exp:
                            raise AuthorizationError(
                                f"Approval record '{approval_uuid}' has expired."
                            )
                    if (
                        spec.action_class != ActionClass.READ_ONLY
                        and approval_rec.approved_by_user_id != principal.user_id
                    ):
                        raise AuthorizationError(
                            "Approval was granted by a different user than the MCP principal."
                        )
        except DiffloreError as exc:
            self._record_mcp_audit(
                principal,
                tool_name=tool_name,
                action_class=spec.action_class,
                repository_id=repo.id if repo is not None else None,
                request_id=request_id,
                ok=False,
                error_code=exc.error_code,
                approval_id=approval_uuid,
                approved_by_user_id=principal.user_id,
            )
            raise

        repo_full_name = (
            repo.full_name if repo is not None else str(raw_repo or "workspace/unknown")
        )
        branch_name = str(raw_branch or (repo.default_branch if repo is not None else "main"))
        repo_dir = self._repo_dirs.get(repo_full_name)
        gh_token = (
            self._settings.github_token.get_secret_value() if self._settings.github_token else None
        )
        gh_client = GitHubClient(token=gh_token, api_base_url=self._settings.github_api_base_url)

        def _run_in_context(
            effective_repo_dir: Path | None,
            task_ws: TaskGitWorkspace | None = None,
        ) -> ToolResult:
            ctx = ToolExecutionContext(
                request_id=request_id,
                workspace_id=principal.workspace_id,
                repository_id=repo.id
                if repo is not None
                else uuid.uuid5(uuid.NAMESPACE_DNS, repo_full_name),
                repo_full_name=repo_full_name,
                branch_name=branch_name,
                user_id=principal.user_id,
                conversation_id=approval_rec.conversation_id if approval_rec else None,
                db=self._db,
                retrieval_service=self._retrieval_service,
                repo_dir=effective_repo_dir,
                settings=self._settings,
                approval_id=approval_uuid,
                approved_by_user_id=principal.user_id,
                working_branch=(
                    task_ws.working_branch
                    if task_ws is not None and task_ws.working_branch
                    else (approval_rec.working_branch if approval_rec else None)
                ),
                task_workspace=task_ws,
                github_client=gh_client,
            )
            if spec.action_class == ActionClass.READ_ONLY and self._readonly.has_tool(tool_name):
                return self._readonly.execute(tool_name, arguments, ctx)
            return self._mutating.execute(tool_name, arguments, ctx)

        needs_task_ws = (
            not is_github
            and (
                spec.action_class == ActionClass.MUTATING
                or tool_name in {"git_diff", "open_pull_request"}
            )
            and repo_dir is None
            and repo is not None
            and approval_rec is not None
        )
        try:
            if needs_task_ws and approval_rec is not None and repo is not None:
                clone_url = (
                    self._clone_urls.get(repo.full_name)
                    or f"https://github.com/{repo.full_name}.git"
                )
                task_ws = self._get_or_create_task_workspace(
                    approval=approval_rec,
                    clone_url=clone_url,
                    base_branch=branch_name,
                    create_branch=tool_name != "create_branch",
                )
                result = _run_in_context(task_ws.repo_dir, task_ws)
            else:
                result = _run_in_context(repo_dir, None)
        except DiffloreError as exc:
            self._record_mcp_audit(
                principal,
                tool_name=tool_name,
                action_class=spec.action_class,
                repository_id=repo.id if repo is not None else None,
                request_id=request_id,
                ok=False,
                error_code=exc.error_code,
                approval_id=approval_uuid,
                approved_by_user_id=principal.user_id,
            )
            raise
        except Exception:
            self._record_mcp_audit(
                principal,
                tool_name=tool_name,
                action_class=spec.action_class,
                repository_id=repo.id if repo is not None else None,
                request_id=request_id,
                ok=False,
                error_code="internal_error",
                approval_id=approval_uuid,
                approved_by_user_id=principal.user_id,
            )
            raise

        self._record_mcp_audit(
            principal,
            tool_name=tool_name,
            action_class=spec.action_class,
            repository_id=repo.id if repo is not None else None,
            request_id=request_id,
            ok=result.ok,
            error_code=result.error_code,
            approval_id=approval_uuid,
            approved_by_user_id=principal.user_id,
        )

        if result.ok:
            return {
                "content": [{"type": "text", "text": result.output}],
                "isError": False,
                "metadata": {
                    "tool_name": result.tool_name,
                    "truncated": result.truncated,
                    "citations": [
                        dataclasses.asdict(c) if dataclasses.is_dataclass(c) else c.model_dump()
                        for c in result.citations
                    ],
                },
            }

        err_payload = {
            "error_code": result.error_code,
            "error_message": result.error_message,
            "output": result.output,
        }
        return {
            "content": [{"type": "text", "text": json.dumps(err_payload, indent=2)}],
            "isError": True,
            "metadata": {"error_code": result.error_code},
        }

    def _find_tool_spec(self, tool_name: str) -> ToolSpec | None:
        if tool_name == "search_web" and not self._settings.search_web_enabled:
            return None
        for spec in self._readonly.list_specs():
            if spec.name == tool_name:
                return spec
        for spec in self._mutating.list_specs():
            if spec.name == tool_name:
                return spec
        return None


def run_stdio_server(
    *,
    token: str | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    server: DiffloreMcpServer | None = None,
) -> int:
    """Run the Difflore MCP server over newline-delimited JSON-RPC stdio."""
    import os

    resolved_token = token or os.environ.get("DIFFLORE_MCP_TOKEN")
    if server is not None:
        mcp = server
        for line in stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                raw = json.loads(stripped)
            except json.JSONDecodeError as exc:
                resp = JsonRpcResponse(
                    error=JsonRpcError(code=-32700, message=f"Parse error: {exc}")
                )
                stdout.write(resp.model_dump_json(exclude_none=True) + "\n")
                stdout.flush()
                continue
            response = mcp.handle_request(raw, bearer_token=resolved_token)
            if response is not None:
                stdout.write(response.model_dump_json(exclude_none=True) + "\n")
                stdout.flush()
        return 0

    settings = get_settings()
    qdrant_client = QdrantClient(
        url=settings.qdrant_url,
        timeout=settings.difflore_readiness_timeout_seconds,
    )
    redis_client = None
    cache: CacheStore | None = None
    try:
        redis_client = get_redis_client(settings.redis_url, decode_responses=False)
        cache = CacheStore(redis_client)
    except Exception:
        redis_client = None
        cache = None

    try:
        embedder = create_embedding_adapter(settings, cache=cache)
        store = QdrantChunkStore(
            qdrant_client,
            collection_name=settings.qdrant_collection_name,
            embedding_dimension=embedder.dimension,
        )
        retrieval_service = RetrievalService(
            store=store,
            embedder=embedder,
            cache=cache,
            settings=settings,
        )
        with get_session_factory()() as db:
            mcp = DiffloreMcpServer(
                settings=settings,
                db=db,
                retrieval_service=retrieval_service,
            )
            return run_stdio_server(token=resolved_token, stdin=stdin, stdout=stdout, server=mcp)
    finally:
        qdrant_client.close()
        if redis_client is not None:
            redis_client.close()


def main() -> None:
    """CLI entrypoint for `difflore-mcp` stdio server."""
    raise SystemExit(run_stdio_server())


if __name__ == "__main__":
    main()
