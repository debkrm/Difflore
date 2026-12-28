# Implementation — Milestone 8

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M08-mcp-server
- **Scope / Findings Addressed:** Initial Milestone 8 implementation (MCP tool server, resources, auth/workspace scoping, external GitHub MCP integration, interoperability tests, docs) plus verification/tests for uncommitted pre-M8 fixes.

### Completed Work
- `.env.example`: Documented `OPENAI_BASE_URL`, `OPENAI_MODEL` (pre-M8 uncommitted fix) and Milestone 8 MCP settings (`MCP_SERVER_NAME`, `MCP_AUTH_TOKENS`, `MCP_GITHUB_ENABLED`, `MCP_GITHUB_EXTERNAL_URL`) with placeholder-only values.
- `src/difflore/core/config.py`: Added `openai_base_url` (pre-M8 fix) and Milestone 8 MCP settings (`mcp_server_name`, `mcp_server_version`, `mcp_protocol_version`, `mcp_auth_tokens`, `mcp_github_enabled`, `mcp_github_external_url`).
- `src/difflore/core/errors.py`: Added `AuthorizationError` (`status_code = 403`, `error_code = "forbidden"`).
- `src/difflore/agent/llm.py`: Verified pre-M8 fixes passing `base_url=cfg.openai_base_url` in `create_llm_adapter` and surfacing HTTP error response body snippets in `OpenAILLMAdapter.generate`.
- `src/difflore/bot/discord_bot.py`: Verified pre-M8 `_truncate_markdown_cleanly` helper used in `format_discord_fix_reply` and `format_discord_ask_reply` to truncate on boundaries and close open code fences.
- `src/difflore/mcp/schemas.py`: Defined JSON-RPC 2.0, MCP tool schema/annotations, MCP resource/template/content, and `NormalizedToolError` models.
- `src/difflore/mcp/auth.py`: Implemented fail-closed `McpAuthenticator`, `McpPrincipal`, scope authorization (`authorize_mcp_tool_call`), and workspace-scoped repository resolution (`resolve_scoped_repository`).
- `src/difflore/mcp/resources.py`: Implemented workspace-scoped `difflore://` resource listing, templates, and reading (`repositories`, `summary`, `symbols`, `reports`) with `AuditEvent` logging.
- `src/difflore/integrations/github_mcp.py`: Implemented `GitHubMcpAdapter` (GitHub REST API v3 and optional external MCP HTTP JSON-RPC bridge) with normalized errors (`normalize_github_http_error`, `normalize_github_exception`) preserving provider metadata (`github_request_id`, `rate_limit_remaining`, `status_code`, `documentation_url`), plus `github_get_repository`, `github_list_issues`, `github_get_issue`, `github_list_pull_requests`, `github_get_pull_request`, and approval-gated `github_create_issue_comment`.
- `src/difflore/mcp/server.py`: Implemented `DiffloreMcpServer` (JSON-RPC 2.0 `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/templates/list`, `resources/read`) dispatching through `ReadOnlyToolRegistry` and `MutatingToolRegistry` with `ActionApproval`, `ToolExecution`, and `AuditEvent` persistence, plus `run_stdio_server` / `main`.
- `src/difflore/api/routes/v1/mcp.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/deps.py`: Mounted `POST /api/v1/mcp` with `get_mcp_server` dependency and HTTP 401/403 status mapping.
- `pyproject.toml`: Added `difflore-mcp = "difflore.mcp.server:main"` console script entrypoint.
- `docs/mcp-server.md`: Documented installation, transports (HTTP & stdio), authentication, workspace scoping, roles/scopes, tools, resources, client configuration, and audit trail.
- `tests/unit/test_config_and_logging.py`: Isolated `test_settings_defaults_and_secret_masking` from local `.env` (`_env_file=None`) and asserted `openai_base_url`/`openai_model` defaults.
- `tests/unit/test_llm_and_tools.py`: Added unit tests for `openai_base_url` wiring, `OpenAILLMAdapter` HTTP error detail, and Discord markdown code-fence truncation.
- `tests/unit/test_mcp_auth_and_github.py`: Added unit tests for MCP token parsing, fail-closed auth, scope checks, and `GitHubMcpAdapter` success/error normalization/metadata.
- `tests/integration/test_mcp_server.py`: Added integration test covering `resources/list`, `resources/read`, cross-workspace denial, native read-only tool execution, approval-gated rejection/execution, and `ToolExecution`/`AuditEvent` persistence.
- `tests/e2e/test_mcp_interoperability_e2e.py`: Added E2E interoperability tests for external MCP clients over both HTTP (`POST /api/v1/mcp`) and stdio (`run_stdio_server`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `109 passed, 1 skipped, 2 warnings in 14.15s` (exit 0; skipped test is the pre-existing live-service `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- `GitHubMcpAdapter` targets GitHub REST API v3 by default (for free-build offline/local compatibility) and supports forwarding to an external MCP HTTP JSON-RPC endpoint when `MCP_GITHUB_EXTERNAL_URL` is configured.
- Jira and Postgres MCP connectors remain deferred per `MILESTONES.md` and `AGENTS.md`.
- `MCP_AUTH_TOKENS` is fail-closed when unset; tests use ephemeral fake tokens and mocked HTTP transports.

### Known Issues / Notes for Reviewer
- Uncommitted pre-M8 fixes in `.env.example`, `src/difflore/agent/llm.py`, `src/difflore/bot/discord_bot.py`, and `src/difflore/core/config.py` are included in the working tree alongside Milestone 8 changes and covered by unit tests.
- Live external MCP client (e.g. Claude Desktop) and live GitHub API were not exercised against network endpoints; HTTP and stdio MCP interoperability were verified end-to-end with `TestClient`, `StringIO`, and `httpx.MockTransport`.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M08-mcp-server
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1–8 and the malformed UUID configuration check.

### Completed Work
- `src/difflore/mcp/server.py`:
  - **Finding 1:** Required `resolve_scoped_repository` (via `_resolve_repo_for_tool`) for all GitHub MCP tools when `db` is present, rejecting both unregistered and cross-workspace repositories.
  - **Finding 2:** Removed `approved_by_user_id` fallback from `ActionApproval`; required `principal.user_id` for all mutating/external tools, bound `ctx.approved_by_user_id` strictly to `principal.user_id`, populated `ctx.conversation_id`/`ctx.working_branch` from the approval record, and passed `approval_id` and `approved_by_user_id` to `_record_mcp_audit`.
  - **Finding 4:** Provisioned `TaskGitWorkspace` (and `GitHubClient`) in `_call_tool` for mutating/git tools when `repo_dir` is not pre-supplied, checking out `approval_rec.working_branch` so approved mutating tools execute through both HTTP and stdio transports.
  - **Finding 5:** Preserved `branch` in `arguments` whenever `"branch"` is a declared field of `spec.input_model` (such as `GetGitHistoryInput`) so `GetGitHistoryInput._validate_ref` runs over MCP.
  - **Finding 6:** Enforced `authorize_mcp_tool_call(..., action_class=ActionClass.READ_ONLY, tool_name=method)` on `resources/list`, `resources/templates/list`, and `resources/read` with `AuditEvent` logging on denial.
  - **Finding 8:** Wrapped repository resolution, `user_id` requirement, and `approval_id` validation in `try/except DiffloreError` to record denied `AuditEvent` rows before re-raising.
- `src/difflore/mcp/resources.py`:
  - **Finding 3:** Removed nonexistent `r.is_active` from `difflore://workspaces/{workspace_id}/repositories` serialization and replaced it with `created_at`.
- `src/difflore/mcp/auth.py`:
  - Caught malformed UUID strings in `workspace_id` and `user_id` token configuration and raised `AuthorizationError`.
- `docs/mcp-server.md`:
  - **Finding 7:** Updated documentation to state `user_id` is required on tokens for mutating/external tools and aligned the audit trail description (`AuditEvent` `tool_name="mcp:<tool>"` / `"mcp.resources/read"`, `approval_id`, `approved_by_user_id`, `target_summary`, `outcome`; `ToolExecution` for tool calls).
- `tests/unit/test_mcp_auth_and_github.py` & `tests/integration/test_mcp_server.py`:
  - Added regression tests for Findings 1–8 and malformed UUID token configuration (`test_mcp_security_scoping_approvals_validation_and_mutating_workspace`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `110 passed, 1 skipped, 2 warnings in 15.34s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- `test_mcp_security_scoping_approvals_validation_and_mutating_workspace` exercises `TaskGitWorkspace` against a local `git init` origin repository with `ingestion_allow_local_clone=True`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M08-mcp-server
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 9–12.

### Completed Work
- `src/difflore/mcp/server.py`:
  - **Finding 9:** Removed the nonexistent `repo.remote_url` lookup; derived clone URLs from `self._clone_urls.get(repo.full_name) or f"https://github.com/{repo.full_name}.git"` and wrapped workspace provisioning + execution in `try/except` so provisioning failures are recorded in `AuditEvent`.
  - **Finding 10:** Replaced per-call temporary workspace deletion with `_get_or_create_task_workspace`, persisting an isolated workspace per `approval_id` under `artifact_storage_path/mcp_workspaces/<approval_id>` so sequential approved tool calls (e.g., `write_file` followed by `git_diff`) operate on the same task branch.
  - **Finding 11:** Passed `audit_tool_name=f"mcp.{method}"` for resource scope-denial audits so resource `AuditEvent.tool_name` consistently emits `mcp.resources/read`, `mcp.resources/list`, and `mcp.resources/templates/list` matching `docs/mcp-server.md`.
- `src/difflore/mcp/auth.py`:
  - **Finding 12:** Handled `json.JSONDecodeError` and invalid JSON shapes in `parse_configured_tokens` and `McpAuthenticator.__init__`, raising `AuthorizationError` (HTTP `401` / JSON-RPC `-32001`) instead of an uncaught `500`.
- `tests/unit/test_mcp_auth_and_github.py` & `tests/integration/test_mcp_server.py`:
  - Removed the ad hoc `repo_a.remote_url` attribute assignment, passed `clone_urls` cleanly to `DiffloreMcpServer`, added a sequential `write_file` -> `git_diff` persistence assertion (Finding 10), asserted `tool_name="mcp.resources/read"` on resource denial audits (Finding 11), and added unit tests for malformed JSON `MCP_AUTH_TOKENS` (Finding 12).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `110 passed, 1 skipped, 2 warnings in 14.58s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- Per-approval MCP workspaces are stored under `artifact_storage_path/mcp_workspaces/<approval_id>` so sequential tool calls share state without touching the source repository or primary branch.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M08-mcp-server
- **Scope / Findings Addressed:** Addresses Review Round 3 Finding 13 (cross-workspace approval reuse and workspace poisoning).

### Completed Work
- `src/difflore/mcp/server.py`:
  - Validated `ActionApproval` inside `_call_tool`'s audited `try/except` block before any workspace provisioning or tool execution: verified existence, `workspace_id == principal.workspace_id`, `repository_id == repo.id`, `status == "approved"`, non-expiration, and (for non-`READ_ONLY` tools) `approved_by_user_id == principal.user_id`.
  - Scoped persisted approval workspaces under `artifact_storage_path/mcp_workspaces/<workspace_id>/<approval_id>` and bound them with a sidecar `<ws_dir>.meta.json` marker (`approval_id`, `workspace_id`, `repository_id`) verified on every reuse.
- `tests/integration/test_mcp_server.py`:
  - Added `test_mcp_cross_workspace_approval_isolation_and_poisoning` verifying (a) workspace A cannot use workspace B's `approval_id` for `git_diff`, (b) workspace A cannot create or poison workspace B's approval workspace directory via `write_file`, and (c) workspace B's subsequent `write_file` succeeds in B's own repository.

### Verification Checks Run
- `.venv/bin/ruff format src tests` -> `1 file reformatted, 111 files left unchanged` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `111 passed, 1 skipped, 2 warnings in 14.61s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.
