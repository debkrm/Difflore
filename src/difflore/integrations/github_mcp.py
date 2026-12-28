"""GitHub external MCP integration with normalized errors and provider metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, Field

from difflore.core.errors import ValidationError
from difflore.db.models import ActionClass
from difflore.mcp.schemas import NormalizedToolError
from difflore.tools.base import ToolExecutionContext, ToolResult, ToolSpec


class GitHubRepoInput(BaseModel):
    """Input for `github_get_repository`."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")


class GitHubListIssuesInput(BaseModel):
    """Input for `github_list_issues`."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")
    state: str = Field(default="open", pattern="^(open|closed|all)$")
    limit: int = Field(default=10, ge=1, le=50)


class GitHubIssueInput(BaseModel):
    """Input for `github_get_issue`."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")
    issue_number: int = Field(ge=1)


class GitHubListPullRequestsInput(BaseModel):
    """Input for `github_list_pull_requests`."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")
    state: str = Field(default="open", pattern="^(open|closed|all)$")
    limit: int = Field(default=10, ge=1, le=50)


class GitHubPullRequestInput(BaseModel):
    """Input for `github_get_pull_request`."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")
    pull_number: int = Field(ge=1)


class GitHubCreateIssueCommentInput(BaseModel):
    """Input for `github_create_issue_comment` (approval-gated external side effect)."""

    repository: str = Field(min_length=3, description="Repository in 'owner/name' format")
    issue_number: int = Field(ge=1)
    body: str = Field(min_length=1, max_length=65536)


def _split_repo(repo_full_name: str) -> tuple[str, str]:
    parts = [p for p in repo_full_name.strip().split("/") if p]
    if len(parts) != 2:
        raise ValidationError(
            "repository must be in 'owner/name' format",
            details={"repository": repo_full_name},
        )
    return parts[0], parts[1]


def normalize_github_http_error(
    response: httpx.Response,
    *,
    provider: str = "github",
) -> NormalizedToolError:
    """Normalize a GitHub HTTP error response while preserving provider metadata."""
    status = response.status_code
    headers = response.headers
    metadata: dict[str, Any] = {
        "provider": provider,
        "status_code": status,
    }
    if req_id := headers.get("x-github-request-id"):
        metadata["github_request_id"] = req_id
    if rl_rem := headers.get("x-ratelimit-remaining"):
        metadata["rate_limit_remaining"] = rl_rem
    if rl_reset := headers.get("x-ratelimit-reset"):
        metadata["rate_limit_reset"] = rl_reset
    if retry_after := headers.get("retry-after"):
        metadata["retry_after"] = retry_after

    message = f"GitHub API returned HTTP {status}"
    try:
        body = response.json()
        if isinstance(body, dict):
            if body.get("message"):
                message = str(body["message"])
            if body.get("documentation_url"):
                metadata["documentation_url"] = str(body["documentation_url"])
            if body.get("errors"):
                metadata["provider_errors"] = body["errors"]
    except ValueError:
        if response.text.strip():
            message = response.text.strip()[:300]

    rate_limited = status == 429 or (
        status == 403 and str(metadata.get("rate_limit_remaining", "")).strip() == "0"
    )
    if status == 401:
        code, retryable = "authentication_error", False
    elif rate_limited:
        code, retryable = "rate_limited", True
    elif status == 403:
        code, retryable = "permission_denied", False
    elif status == 404:
        code, retryable = "not_found", False
    elif status == 422:
        code, retryable = "validation_error", False
    elif status >= 500:
        code, retryable = "upstream_unavailable", True
    else:
        code, retryable = "external_tool_error", False

    return NormalizedToolError(
        code=code,
        message=message,
        provider=provider,
        retryable=retryable,
        metadata=metadata,
    )


def normalize_github_exception(
    exc: Exception,
    *,
    provider: str = "github",
) -> NormalizedToolError:
    """Normalize a transport or unexpected exception from an external GitHub call."""
    if isinstance(exc, ValidationError):
        return NormalizedToolError(
            code="validation_error",
            message=exc.message,
            provider=provider,
            retryable=False,
            metadata={"provider": provider, **exc.details},
        )
    if isinstance(exc, httpx.TimeoutException):
        return NormalizedToolError(
            code="upstream_timeout",
            message=f"External GitHub request timed out: {exc}",
            provider=provider,
            retryable=True,
            metadata={"provider": provider, "exception_type": type(exc).__name__},
        )
    return NormalizedToolError(
        code="upstream_unavailable",
        message=f"External GitHub request failed: {exc}",
        provider=provider,
        retryable=True,
        metadata={"provider": provider, "exception_type": type(exc).__name__},
    )


@dataclass
class GitHubMcpCallOutcome:
    """Normalized result from an external GitHub MCP tool call."""

    ok: bool
    data: Any = None
    error: NormalizedToolError | None = None
    metadata: dict[str, Any] | None = None


class GitHubMcpAdapter:
    """External GitHub MCP integration (REST API v3 or external MCP JSON-RPC bridge)."""

    provider_name = "github"

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base_url: str = "https://api.github.com",
        external_mcp_url: str | None = None,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._token = token
        self._api_base_url = api_base_url.rstrip("/")
        self._external_mcp_url = external_mcp_url.rstrip("/") if external_mcp_url else None
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> GitHubMcpCallOutcome:
        url = f"{self._api_base_url}{path}"
        try:
            if self._http_client is not None:
                resp = self._http_client.request(
                    method, url, params=params, json=json_body, headers=self._headers()
                )
            else:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    resp = client.request(
                        method, url, params=params, json=json_body, headers=self._headers()
                    )
        except httpx.HTTPError as exc:
            return GitHubMcpCallOutcome(ok=False, error=normalize_github_exception(exc))

        meta: dict[str, Any] = {"provider": self.provider_name, "status_code": resp.status_code}
        if req_id := resp.headers.get("x-github-request-id"):
            meta["github_request_id"] = req_id
        if rl_rem := resp.headers.get("x-ratelimit-remaining"):
            meta["rate_limit_remaining"] = rl_rem

        if resp.status_code >= 400:
            return GitHubMcpCallOutcome(
                ok=False,
                error=normalize_github_http_error(resp, provider=self.provider_name),
                metadata=meta,
            )

        return GitHubMcpCallOutcome(ok=True, data=resp.json(), metadata=meta)

    def call_external_mcp(self, tool_name: str, arguments: dict[str, Any]) -> GitHubMcpCallOutcome:
        """Forward a tool call to an external GitHub MCP JSON-RPC endpoint if configured."""
        if not self._external_mcp_url:
            raise ValidationError("external_mcp_url is not configured")
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            if self._http_client is not None:
                resp = self._http_client.post(self._external_mcp_url, json=payload, headers=headers)
            else:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    resp = client.post(self._external_mcp_url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            return GitHubMcpCallOutcome(ok=False, error=normalize_github_exception(exc))

        if resp.status_code >= 400:
            return GitHubMcpCallOutcome(ok=False, error=normalize_github_http_error(resp))

        body = resp.json()
        if body.get("error"):
            err = body["error"]
            return GitHubMcpCallOutcome(
                ok=False,
                error=NormalizedToolError(
                    code="external_mcp_error",
                    message=str(err.get("message") or "External MCP error"),
                    provider=self.provider_name,
                    retryable=False,
                    metadata={"provider": self.provider_name, "rpc_error": err},
                ),
            )
        return GitHubMcpCallOutcome(
            ok=True,
            data=body.get("result"),
            metadata={"provider": self.provider_name, "transport": "external_mcp_http"},
        )

    def get_repository(self, repo_full_name: str) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp("get_repository", {"owner": owner, "repo": name})
        outcome = self._request("GET", f"/repos/{owner}/{name}")
        if not outcome.ok or not isinstance(outcome.data, dict):
            return outcome
        d = outcome.data
        return GitHubMcpCallOutcome(
            ok=True,
            data={
                "full_name": d.get("full_name", repo_full_name),
                "description": d.get("description"),
                "default_branch": d.get("default_branch"),
                "private": d.get("private"),
                "html_url": d.get("html_url"),
                "open_issues_count": d.get("open_issues_count"),
                "language": d.get("language"),
            },
            metadata=outcome.metadata,
        )

    def list_issues(
        self, repo_full_name: str, *, state: str = "open", limit: int = 10
    ) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp(
                "list_issues", {"owner": owner, "repo": name, "state": state, "per_page": limit}
            )
        outcome = self._request(
            "GET", f"/repos/{owner}/{name}/issues", params={"state": state, "per_page": limit}
        )
        if not outcome.ok or not isinstance(outcome.data, list):
            return outcome
        items = [
            {
                "number": item.get("number"),
                "title": item.get("title"),
                "state": item.get("state"),
                "html_url": item.get("html_url"),
                "is_pull_request": "pull_request" in item,
            }
            for item in outcome.data
        ]
        return GitHubMcpCallOutcome(ok=True, data=items, metadata=outcome.metadata)

    def get_issue(self, repo_full_name: str, issue_number: int) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp(
                "get_issue", {"owner": owner, "repo": name, "issue_number": issue_number}
            )
        outcome = self._request("GET", f"/repos/{owner}/{name}/issues/{issue_number}")
        if not outcome.ok or not isinstance(outcome.data, dict):
            return outcome
        d = outcome.data
        return GitHubMcpCallOutcome(
            ok=True,
            data={
                "number": d.get("number"),
                "title": d.get("title"),
                "state": d.get("state"),
                "body": d.get("body"),
                "html_url": d.get("html_url"),
                "user": (d.get("user") or {}).get("login"),
            },
            metadata=outcome.metadata,
        )

    def list_pull_requests(
        self, repo_full_name: str, *, state: str = "open", limit: int = 10
    ) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp(
                "list_pull_requests",
                {"owner": owner, "repo": name, "state": state, "per_page": limit},
            )
        outcome = self._request(
            "GET", f"/repos/{owner}/{name}/pulls", params={"state": state, "per_page": limit}
        )
        if not outcome.ok or not isinstance(outcome.data, list):
            return outcome
        items = [
            {
                "number": item.get("number"),
                "title": item.get("title"),
                "state": item.get("state"),
                "html_url": item.get("html_url"),
                "head": (item.get("head") or {}).get("ref"),
                "base": (item.get("base") or {}).get("ref"),
            }
            for item in outcome.data
        ]
        return GitHubMcpCallOutcome(ok=True, data=items, metadata=outcome.metadata)

    def get_pull_request(self, repo_full_name: str, pull_number: int) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp(
                "get_pull_request", {"owner": owner, "repo": name, "pull_number": pull_number}
            )
        outcome = self._request("GET", f"/repos/{owner}/{name}/pulls/{pull_number}")
        if not outcome.ok or not isinstance(outcome.data, dict):
            return outcome
        d = outcome.data
        return GitHubMcpCallOutcome(
            ok=True,
            data={
                "number": d.get("number"),
                "title": d.get("title"),
                "state": d.get("state"),
                "body": d.get("body"),
                "html_url": d.get("html_url"),
                "head": (d.get("head") or {}).get("ref"),
                "base": (d.get("base") or {}).get("ref"),
                "mergeable": d.get("mergeable"),
            },
            metadata=outcome.metadata,
        )

    def create_issue_comment(
        self, repo_full_name: str, issue_number: int, body: str
    ) -> GitHubMcpCallOutcome:
        owner, name = _split_repo(repo_full_name)
        if self._external_mcp_url:
            return self.call_external_mcp(
                "create_issue_comment",
                {"owner": owner, "repo": name, "issue_number": issue_number, "body": body},
            )
        outcome = self._request(
            "POST",
            f"/repos/{owner}/{name}/issues/{issue_number}/comments",
            json_body={"body": body},
        )
        if not outcome.ok or not isinstance(outcome.data, dict):
            return outcome
        d = outcome.data
        return GitHubMcpCallOutcome(
            ok=True,
            data={
                "id": d.get("id"),
                "html_url": d.get("html_url"),
                "body": d.get("body"),
            },
            metadata=outcome.metadata,
        )


def build_github_mcp_tool_specs() -> list[ToolSpec]:
    """Return ToolSpecs for the external GitHub MCP integration."""
    return [
        ToolSpec(
            name="github_get_repository",
            description="Fetch GitHub repository metadata via the external GitHub integration.",
            action_class=ActionClass.READ_ONLY,
            input_model=GitHubRepoInput,
            timeout_seconds=15.0,
            max_output_bytes=32768,
        ),
        ToolSpec(
            name="github_list_issues",
            description="List issues in a GitHub repository.",
            action_class=ActionClass.READ_ONLY,
            input_model=GitHubListIssuesInput,
            timeout_seconds=15.0,
            max_output_bytes=32768,
        ),
        ToolSpec(
            name="github_get_issue",
            description="Fetch details for a specific GitHub issue.",
            action_class=ActionClass.READ_ONLY,
            input_model=GitHubIssueInput,
            timeout_seconds=15.0,
            max_output_bytes=32768,
        ),
        ToolSpec(
            name="github_list_pull_requests",
            description="List pull requests in a GitHub repository.",
            action_class=ActionClass.READ_ONLY,
            input_model=GitHubListPullRequestsInput,
            timeout_seconds=15.0,
            max_output_bytes=32768,
        ),
        ToolSpec(
            name="github_get_pull_request",
            description="Fetch details for a specific GitHub pull request.",
            action_class=ActionClass.READ_ONLY,
            input_model=GitHubPullRequestInput,
            timeout_seconds=15.0,
            max_output_bytes=32768,
        ),
        ToolSpec(
            name="github_create_issue_comment",
            description=(
                "Post a comment on a GitHub issue or PR (requires explicit user approval)."
            ),
            action_class=ActionClass.EXTERNAL_SIDE_EFFECT,
            input_model=GitHubCreateIssueCommentInput,
            timeout_seconds=15.0,
            max_output_bytes=16384,
        ),
    ]


def _outcome_to_tool_result(tool_name: str, outcome: GitHubMcpCallOutcome) -> ToolResult:
    if outcome.ok:
        return ToolResult(
            tool_name=tool_name,
            ok=True,
            output=json.dumps(
                {"data": outcome.data, "metadata": outcome.metadata or {}},
                indent=2,
            ),
        )
    assert outcome.error is not None
    return ToolResult(
        tool_name=tool_name,
        ok=False,
        output=json.dumps(outcome.error.model_dump(), indent=2),
        error_code=outcome.error.code,
        error_message=outcome.error.message,
    )


def execute_github_mcp_tool(
    tool_name: str,
    validated_args: BaseModel,
    ctx: ToolExecutionContext,
    adapter: GitHubMcpAdapter,
) -> ToolResult:
    """Dispatch a validated GitHub MCP tool call through `GitHubMcpAdapter`."""
    try:
        if isinstance(validated_args, GitHubRepoInput):
            outcome = adapter.get_repository(validated_args.repository)
        elif isinstance(validated_args, GitHubListIssuesInput):
            outcome = adapter.list_issues(
                validated_args.repository,
                state=validated_args.state,
                limit=validated_args.limit,
            )
        elif isinstance(validated_args, GitHubIssueInput):
            outcome = adapter.get_issue(validated_args.repository, validated_args.issue_number)
        elif isinstance(validated_args, GitHubListPullRequestsInput):
            outcome = adapter.list_pull_requests(
                validated_args.repository,
                state=validated_args.state,
                limit=validated_args.limit,
            )
        elif isinstance(validated_args, GitHubPullRequestInput):
            outcome = adapter.get_pull_request(
                validated_args.repository, validated_args.pull_number
            )
        elif isinstance(validated_args, GitHubCreateIssueCommentInput):
            outcome = adapter.create_issue_comment(
                validated_args.repository,
                validated_args.issue_number,
                validated_args.body,
            )
        else:
            return ToolResult(
                tool_name=tool_name,
                ok=False,
                output="",
                error_code="unsupported_tool",
                error_message=f"Unsupported GitHub MCP tool '{tool_name}'.",
            )
    except Exception as exc:  # noqa: BLE001
        outcome = GitHubMcpCallOutcome(ok=False, error=normalize_github_exception(exc))

    return _outcome_to_tool_result(tool_name, outcome)
