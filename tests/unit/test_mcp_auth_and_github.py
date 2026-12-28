"""Unit tests for MCP authentication, authorization, and GitHub MCP integration."""

from __future__ import annotations

import uuid

import httpx
import pytest

from difflore.core.config import Settings
from difflore.core.errors import AuthorizationError
from difflore.db.models import ActionClass
from difflore.integrations.github_mcp import (
    GitHubMcpAdapter,
    GitHubRepoInput,
    execute_github_mcp_tool,
    normalize_github_exception,
)
from difflore.mcp.auth import (
    McpAuthenticator,
    McpPrincipal,
    authorize_mcp_tool_call,
    parse_configured_tokens,
)
from difflore.tools.base import ToolExecutionContext

pytestmark = pytest.mark.unit


def test_parse_configured_tokens_supports_json_and_csv() -> None:
    ws_id = str(uuid.uuid4())
    json_cfg = Settings(
        _env_file=None,
        mcp_auth_tokens=f'[{{"token": "tok-a", "workspace_id": "{ws_id}", "role": "writer"}}]',
    )
    parsed_json = parse_configured_tokens(json_cfg)
    assert parsed_json["tok-a"]["workspace_id"] == ws_id
    assert parsed_json["tok-a"]["role"] == "writer"

    csv_cfg = Settings(_env_file=None, mcp_auth_tokens=f"tok-b:{ws_id}:reader")
    parsed_csv = parse_configured_tokens(csv_cfg)
    assert parsed_csv["tok-b"]["workspace_id"] == ws_id
    assert parsed_csv["tok-b"]["role"] == "reader"


def test_mcp_authenticator_fail_closed_and_scope_checks() -> None:
    empty_auth = McpAuthenticator(Settings(_env_file=None, mcp_auth_tokens=None))
    with pytest.raises(AuthorizationError, match="not configured"):
        empty_auth.authenticate("Bearer anything")

    ws_id = uuid.uuid4()
    auth = McpAuthenticator(
        Settings(_env_file=None, mcp_auth_tokens=f"secret-reader:{ws_id}:reader")
    )
    with pytest.raises(AuthorizationError, match="Missing"):
        auth.authenticate(None)
    with pytest.raises(AuthorizationError, match="Invalid"):
        auth.authenticate("Bearer wrong-token")

    bad_uuid_auth = McpAuthenticator(Settings(_env_file=None, mcp_auth_tokens="tok:default:reader"))
    with pytest.raises(AuthorizationError, match="Invalid MCP token workspace_id"):
        bad_uuid_auth.authenticate("Bearer tok")

    bad_json_settings = Settings(_env_file=None, mcp_auth_tokens="[not-json")
    with pytest.raises(AuthorizationError, match="Invalid JSON"):
        parse_configured_tokens(bad_json_settings)
    bad_json_auth = McpAuthenticator(bad_json_settings)
    with pytest.raises(AuthorizationError, match="Invalid JSON"):
        bad_json_auth.authenticate("Bearer anything")

    principal = auth.authenticate("Bearer secret-reader")
    assert principal.workspace_id == ws_id
    assert principal.scopes == frozenset({"read"})

    authorize_mcp_tool_call(principal, action_class=ActionClass.READ_ONLY, tool_name="read_file")
    with pytest.raises(AuthorizationError, match="write"):
        authorize_mcp_tool_call(
            principal, action_class=ActionClass.MUTATING, tool_name="write_file"
        )
    with pytest.raises(AuthorizationError, match="external"):
        authorize_mcp_tool_call(
            principal,
            action_class=ActionClass.EXTERNAL_SIDE_EFFECT,
            tool_name="github_create_issue_comment",
        )


def test_github_mcp_adapter_success_and_error_normalization() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/octo/repo":
            return httpx.Response(
                200,
                headers={"x-github-request-id": "req-123", "x-ratelimit-remaining": "4999"},
                json={
                    "full_name": "octo/repo",
                    "description": "Demo repo",
                    "default_branch": "main",
                    "private": False,
                    "html_url": "https://github.com/octo/repo",
                    "open_issues_count": 3,
                    "language": "Python",
                },
            )
        if request.url.path == "/repos/octo/repo/issues":
            return httpx.Response(
                403,
                headers={
                    "x-github-request-id": "req-rl-403",
                    "x-ratelimit-remaining": "0",
                    "x-ratelimit-reset": "1700000000",
                },
                json={
                    "message": "API rate limit exceeded",
                    "documentation_url": "https://docs.github.com/rest",
                },
            )
        if request.url.path == "/repos/octo/missing":
            return httpx.Response(
                404,
                headers={"x-github-request-id": "req-404"},
                json={"message": "Not Found"},
            )
        return httpx.Response(502, text="Bad Gateway")

    adapter = GitHubMcpAdapter(
        token="ghp_fake_token_1234567890",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    ok_res = adapter.get_repository("octo/repo")
    assert ok_res.ok is True
    assert ok_res.data["default_branch"] == "main"
    assert ok_res.metadata["github_request_id"] == "req-123"

    rl_res = adapter.list_issues("octo/repo")
    assert rl_res.ok is False
    assert rl_res.error is not None
    assert rl_res.error.code == "rate_limited"
    assert rl_res.error.retryable is True
    assert rl_res.error.metadata["github_request_id"] == "req-rl-403"
    assert rl_res.error.metadata["rate_limit_remaining"] == "0"
    assert rl_res.error.metadata["documentation_url"] == "https://docs.github.com/rest"

    not_found = adapter.get_repository("octo/missing")
    assert not_found.ok is False
    assert not_found.error is not None
    assert not_found.error.code == "not_found"
    assert not_found.error.retryable is False

    ctx = ToolExecutionContext(
        request_id="req-1",
        workspace_id=uuid.uuid4(),
        repository_id=uuid.uuid4(),
        repo_full_name="octo/repo",
        branch_name="main",
    )
    tool_result = execute_github_mcp_tool(
        "github_get_repository",
        GitHubRepoInput(repository="octo/repo"),
        ctx,
        adapter,
    )
    assert tool_result.ok is True
    assert "octo/repo" in tool_result.output


def test_github_mcp_external_jsonrpc_and_timeout_normalization() -> None:
    def ext_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mcp"
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"ok": True}})

    adapter = GitHubMcpAdapter(
        token="tok",
        external_mcp_url="https://github-mcp.example/mcp",
        http_client=httpx.Client(transport=httpx.MockTransport(ext_handler)),
    )
    res = adapter.get_repository("octo/repo")
    assert res.ok is True
    assert res.data == {"ok": True}
    assert res.metadata["transport"] == "external_mcp_http"

    timeout_err = normalize_github_exception(httpx.ReadTimeout("timed out"))
    assert timeout_err.code == "upstream_timeout"
    assert timeout_err.retryable is True

    principal = McpPrincipal(token_id="t", workspace_id=uuid.uuid4())
    assert principal.role == "reader"
