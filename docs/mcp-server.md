# Difflore MCP Tool Server

Difflore exposes its repository tools, workspace resources, and external GitHub integration over the **Model Context Protocol (MCP)** using JSON-RPC 2.0.

## Supported Transports

1. **HTTP JSON-RPC Endpoint:** `POST /api/v1/mcp`
   - Served by the Difflore FastAPI application.
   - Authenticates callers using `Authorization: Bearer <token>`.
   - Returns HTTP `200` for JSON-RPC responses, `204` for notifications (e.g. `notifications/initialized`), `401` for missing/invalid tokens, and `403` for cross-workspace or insufficient-scope requests.
2. **Stdio JSON-RPC Server:** `difflore-mcp` (or `python -m difflore.mcp.server`)
   - Reads newline-delimited JSON-RPC 2.0 requests from `stdin` and writes responses to `stdout`.
   - Authenticates using the `DIFFLORE_MCP_TOKEN` environment variable.

## Installation

Install Difflore in your Python environment:

```bash
pip install -e .
```

Verify the `difflore-mcp` CLI entrypoint is available:

```bash
which difflore-mcp
```

## Authentication & Workspace Scoping

MCP access is **fail-closed**: if `MCP_AUTH_TOKENS` is empty or unset, all MCP requests are rejected.

Configure `MCP_AUTH_TOKENS` in `.env` using one of these formats:

- **JSON array (recommended for production and required for `writer`/`admin` mutating calls):**

  ```env
  MCP_AUTH_TOKENS='[{"token":"replace-with-strong-token","workspace_id":"00000000-0000-0000-0000-000000000001","user_id":"00000000-0000-0000-0000-000000000002","role":"writer","subject":"claude-desktop"}]'
  ```

  > Note: Mutating and external side-effect tools require a token bound to a `user_id` that matches the approving user on the persisted `ActionApproval`.

- **Comma-separated shorthand (`token:workspace_uuid:role`):**

  ```env
  MCP_AUTH_TOKENS=replace-with-reader-token:00000000-0000-0000-0000-000000000001:reader
  ```

### Roles & Scopes

| Role | Default Scopes | Permitted Operations |
| --- | --- | --- |
| `reader` | `read` | `initialize`, `ping`, `tools/list`, `resources/*`, and `READ_ONLY` tools |
| `writer` / `developer` | `read`, `write`, `external` | All `reader` operations plus `MUTATING` and `EXTERNAL_SIDE_EFFECT` tools (still requires a persisted `ActionApproval`) |
| `admin` / `owner` | `read`, `write`, `external`, `admin` | Full workspace-scoped access (mutating tools still require `ActionApproval`) |

Every MCP request is bound to the principal's `workspace_id`. Cross-workspace repository or resource access is rejected and logged as an `AuditEvent`.

## Exposed Tools & Resources

### Native Difflore Tools

- **Read-only (`READ_ONLY`):** `search_code`, `read_file`, `list_repository`, `get_git_history`, `search_web` (only when `SEARCH_WEB_ENABLED=true`)
- **Mutating (`MUTATING`, requires `approval_id`):** `write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`
- **External (`EXTERNAL_SIDE_EFFECT`, requires `approval_id`):** `open_pull_request`

### External GitHub MCP Tools (`MCP_GITHUB_ENABLED=true`)

- **Read-only:** `github_get_repository`, `github_list_issues`, `github_get_issue`, `github_list_pull_requests`, `github_get_pull_request`
- **External side effect (requires `approval_id`):** `github_create_issue_comment`

To proxy GitHub tool calls through an external GitHub MCP HTTP server instead of the built-in GitHub REST adapter, set `MCP_GITHUB_EXTERNAL_URL`.

### Resources (`difflore://`)

- `difflore://workspaces/{workspace_id}/repositories`
- `difflore://repositories/{owner}/{name}/summary`
- `difflore://repositories/{owner}/{name}/symbols`
- `difflore://repositories/{owner}/{name}/reports`

## Client Configuration Example (Stdio)

```json
{
  "mcpServers": {
    "difflore": {
      "command": "difflore-mcp",
      "env": {
        "DIFFLORE_MCP_TOKEN": "replace-with-strong-token",
        "DATABASE_URL": "postgresql+psycopg://difflore:difflore@localhost:5432/difflore",
        "MCP_AUTH_TOKENS": "[{\"token\":\"replace-with-strong-token\",\"role\":\"reader\"}]"
      }
    }
  }
}
```

## Security & Audit Trail

- All MCP tool calls are executed through `ReadOnlyToolRegistry` or `MutatingToolRegistry`, inheriting path containment, secret redaction, output size caps, command allowlists, and `ActionApproval` enforcement.
- Tool calls persist `ToolExecution` and `AuditEvent` records (`tool_name="mcp:<tool>"`, `approval_id`, `approved_by_user_id`, `target_summary`, `outcome`) in PostgreSQL; resource reads and denials persist `AuditEvent` records (`tool_name="mcp.resources/read"` or `"mcp.resources/list"`).
