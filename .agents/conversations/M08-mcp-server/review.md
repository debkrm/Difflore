# Review — Milestone 8

## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Expose approved Difflore tools through an MCP server: PASS (with Major Finding 4) — `DiffloreMcpServer` exposes read-only (`search_code`, `read_file`, `list_repository`, `get_git_history`, `search_web`) and GitHub tools over HTTP and stdio JSON-RPC; read-only calls work. Mutating tools are listed but cannot execute through either documented transport.
- Work item — Define stable MCP tool schemas and resource representations: PASS (with Major Finding 3, Minor Finding 5) — `McpToolSchema`, `McpResource`, `McpResourceTemplate`, and `NormalizedToolError` are defined and returned by `tools/list`, `resources/list`, and `resources/templates/list`. The workspace-repositories resource read is broken and the `get_git_history` `branch` field bypasses its input validator.
- Work item — Add authentication, workspace scoping, and authorization to MCP requests: FAIL — fail-closed Bearer auth and scope checks exist, but external GitHub tools bypass workspace scoping for unregistered repositories (Finding 1), tokens without `user_id` can consume any approved `ActionApproval` (Finding 2), and resource reads do not check the `read` scope (Finding 6).
- Work item — Expose useful resources such as repository summaries, indexed symbols, and recent task reports: PASS (with Major Finding 3) — `summary`, `symbols`, and `reports` resources work with workspace isolation; `difflore://workspaces/{workspace_id}/repositories` always fails with an internal error.
- Work item — Add GitHub as the only external MCP integration; defer Jira and Postgres connectors: PASS — only `GitHubMcpAdapter` and `github_*` tools are added; no Jira or Postgres connector.
- Work item — Normalize external tool errors and preserve provider-specific metadata: PASS — `normalize_github_http_error` / `normalize_github_exception` map 401/403/404/422/429/5xx to normalized codes while keeping `github_request_id`, `rate_limit_remaining`, `rate_limit_reset`, `retry_after`, `documentation_url`, and `provider_errors`; unit tests cover them.
- Work item — Test MCP interoperability with at least one external LLM client: PASS (offline) — e2e tests exercise JSON-RPC handshake, notifications, `tools/list`, `tools/call`, and `resources/list` over HTTP (`TestClient`) and stdio (`StringIO`). No live external client (for example Claude Desktop or the official MCP SDK) or live GitHub endpoint was exercised, as noted in `implementation.md`.
- Deliverable — Difflore MCP server: PASS (with Findings 1–4) — `DiffloreMcpServer`, `POST /api/v1/mcp`, `difflore-mcp` stdio entrypoint, and `pyproject.toml` script exist.
- Deliverable — MCP integration test suite: PASS — unit (`tests/unit/test_mcp_auth_and_github.py`), integration (`tests/integration/test_mcp_server.py`), and e2e (`tests/e2e/test_mcp_interoperability_e2e.py`) tests exist and pass.
- Deliverable — One working external MCP connection: PASS (offline, mocked) — `GitHubMcpAdapter` REST calls and the external MCP JSON-RPC bridge are verified with `httpx.MockTransport`; no live external MCP server was connected.
- Deliverable — Documentation for installing and authenticating the MCP server: PASS (with Minor Finding 7) — `docs/mcp-server.md` covers install, HTTP/stdio transports, fail-closed `MCP_AUTH_TOKENS` formats, roles/scopes, tools/resources, client config, and audit behavior; one audit claim is inaccurate.
- Exit criterion — An external MCP-capable client can discover and safely call Difflore tools: FAIL — discovery and read-only calls work, but workspace scoping is bypassed for external GitHub tools (Finding 1), approval binding can be self-authorized (Finding 2), mutating tools cannot execute in production transports (Finding 4), and one advertised resource always errors (Finding 3).
- Exit criterion — Permissions and audit logs apply equally to native and MCP-triggered actions: FAIL — MCP approval handling self-populates `approved_by_user_id` from the approval record (Finding 2), denied cross-workspace tool calls write no `AuditEvent` (Finding 8), resource reads ignore the `read` scope (Finding 6), and the workspace resource failure occurs before audit persistence (Finding 3).
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces (Jira/Postgres) added; local adapters remain default; `.env.example` uses empty placeholders; tests use fake tokens only. Uncommitted pre-M8 fixes (`openai_base_url`, HTTP error detail, Discord markdown truncation) are covered by unit tests and do not add deferred scope.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `109 passed, 1 skipped, 2 warnings in 11.06s` (exit 0); skipped test is the pre-existing live-service RQ test
- `docker compose config -q` -> exit 0
- Inline MCP server checks with an in-memory SQLite database and mocked GitHub transport:
  - workspace A writer token `github_get_repository` on `secretcorp/private` (unregistered) -> `isError: False`, HTTP call `GET https://api.github.com/repos/secretcorp/private`
  - workspace A writer token `github_get_repository` on `org/beta` (registered in workspace B) -> JSON-RPC error `-32003 forbidden`
  - CSV token `ws-a-token:<workspace_a_uuid>:writer` (no `user_id`) consuming `ActionApproval` approved by a different user (`u_b`) for `github_create_issue_comment` -> `isError: False`; MCP audit `approval_id=None approved_by=None user_id=None`; registry audit `approval_id=<approval uuid> approved_by=<u_b uuid> user_id=None`
  - `get_git_history` with `{"branch": "--all"}` against a temp git repo -> `isError: False`, returned commit `91b7140...|A|...|secret commit` from branch `secret-branch`
  - write-only token (`scopes: ["write"]`) `resources/read` of `difflore://repositories/org/alpha/summary` -> success with no scope error
  - `resources/read` of `difflore://workspaces/{ws.id}/repositories` -> JSON-RPC error `-32603 Internal MCP error: 'Repository' object has no attribute 'is_active'`; 0 `AuditEvent` rows with `tool_name="mcp.resources/read"` and 0 related `ToolExecution` rows
  - native `read_file` on cross-workspace repo `org/beta` with workspace A token -> error `-32003`, 0 new `AuditEvent` rows
  - production-shaped server (`DiffloreMcpServer(settings, db=db)` with no `repo_dirs`), valid approved `ActionApproval`, `write_file` and `create_branch` -> `isError: True`, `validation_error: Isolated repository workspace is required for this operation`
  - `mcp_auth_tokens="tok:default:reader"` -> uncaught `ValueError: badly formed hexadecimal UUID string` escapes `handle_request` at `src/difflore/mcp/auth.py:161`
- `git status --short` -> M08 changes only; no temporary files left by this review; review wrote only `.agents/conversations/M08-mcp-server/review.md`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/mcp/server.py:394-402

External GitHub MCP tools only enforce workspace scoping when the requested repository is already registered in PostgreSQL. `_call_tool` runs `resolve_scoped_repository` only inside `if existing is not None`. If the repository is not registered in Difflore at all, the tool call proceeds with `repo=None` and executes the GitHub API request using the server's configured GitHub token. A workspace-scoped MCP token can therefore read GitHub repository metadata, issues, and pull requests for arbitrary repositories accessible to the deployment token, outside its workspace scope.

Expected:
- Always require the target repository to resolve to a `Repository` row in the principal's workspace (for example, call `resolve_scoped_repository` for every GitHub tool call, rejecting unregistered repositories), or otherwise bind allowed external repositories explicitly to the workspace.
- Add tests asserting an unregistered repository and another workspace's repository are both rejected for GitHub read tools.

Evidence:
- `server.py:397-402`: `existing = ...Repository.full_name == ...; if existing is not None: repo = resolve_scoped_repository(...)`; when `existing is None`, `repo` stays `None`.
- Inline check: workspace A token calling `github_get_repository` with `{"repository": "secretcorp/private"}` returned `isError: False` and executed `GET https://api.github.com/repos/secretcorp/private`; the same token calling `org/beta` (registered in workspace B) was correctly rejected with `-32003`.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/mcp/server.py:406-419, 443-451; src/difflore/tools/mutating_registry.py:107-117

MCP approval handling defeats the approver binding in `MutatingToolRegistry._check_approval`. The documented CSV token format (`token:workspace_uuid:role`) and the JSON client example in `docs/mcp-server.md` have no `user_id`, so `principal.user_id` is `None`. In that case `_call_tool` copies `approved_by_user_id` from the `ActionApproval` record itself, so the check `record.approved_by_user_id != ctx.approved_by_user_id` always passes. `ctx.conversation_id` and `ctx.working_branch` are also `None` for MCP calls, so the conversation and working-branch consistency checks are skipped. Any writer-scoped MCP token can therefore consume any approved approval within the same workspace and repository, regardless of who approved it or for which conversation/task. In addition, the MCP-level audit event (`_record_mcp_audit`) is called without `approval_id` or `approved_by_user_id`, so the `mcp:<tool>` audit row records both as `None`.

Expected:
- Do not derive `approved_by_user_id` from the approval record to satisfy the check. Require the authenticated principal to identify the approving user (and reject tokens that cannot be matched to a workspace member for mutating/external tools), or otherwise enforce the approval's workspace/user/conversation/branch binding so mismatches fail closed (threat model TM-05 and §4.1).
- Pass `approval_id` and `approved_by_user_id` into `_record_mcp_audit` so MCP audit records carry the mandatory approval fields (§4.2).
- Add an integration test where a token without `user_id` (or belonging to a different user) attempts to consume an approval approved by another user and is rejected.

Evidence:
- `server.py:408-418`: `approved_by_uuid = principal.user_id`; `if self._db is not None and approved_by_uuid is None: ... approved_by_uuid = approval_rec.approved_by_user_id`.
- `server.py:443-451`: `_record_mcp_audit(...)` call omits `approval_id` and `approved_by_user_id`.
- Inline check: token `ws-a-token:<workspace_a_uuid>:writer` consumed an `ActionApproval` in workspace A approved by a different user (`u_b`) for `github_create_issue_comment` -> `isError: False`; MCP audit row had `approval_id=None approved_by=None user_id=None` and registry audit row had `approved_by=<u_b uuid> user_id=None`.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/mcp/resources.py:160-166

`read_mcp_resource` serializes `"is_active": r.is_active` for the `difflore://workspaces/{workspace_id}/repositories` resource, but the `Repository` model (`src/difflore/db/models.py:104-126`) has no `is_active` column. Every read of that listed/documented resource raises `AttributeError`, which `handle_request` converts to JSON-RPC `-32603 Internal MCP error`. The exception occurs before `_record_resource_audit`, so neither the successful read nor the failure is audited.

Expected:
- Serialize only fields that exist on `Repository` (or add the field to the model/migration if it is intended), and handle the read cleanly.
- Record the resource audit for success and failure paths.
- Add an integration test for `resources/read` of `difflore://workspaces/{workspace_id}/repositories`.

Evidence:
- `resources.py:163-165`: `"default_branch": r.default_branch, "is_active": r.is_active,`.
- Inline check: read returned `{'code': -32603, 'message': "Internal MCP error: 'Repository' object has no attribute 'is_active'"}`; `resources.py:169` audit call was never reached.

## Finding 4

Severity: Major
Status: Open
Location: src/difflore/api/deps.py:156-169; src/difflore/mcp/server.py:404-405, 424-441, 528; src/difflore/tools/mutating.py:39-42, 161, 444

MCP-triggered mutating tools are advertised in `tools/list` and documented as approval-gated, but they cannot execute through either documented transport. `get_mcp_server` (HTTP) and `run_stdio_server` (stdio `main`) construct `DiffloreMcpServer` without `repo_dirs`, and `_call_tool` never provisions a `TaskGitWorkspace` or sets `working_branch` (unlike `PrService`). Every mutating tool requires `ctx.repo_dir` via `_require_repo_dir`, so approved calls fail with `validation_error: Isolated repository workspace is required for this operation`. The integration test passes `repo_dirs={"org/alpha": repo_dir}` manually, which hides the missing production wiring.

Expected:
- Provision an isolated per-task workspace for approved MCP mutating actions (reusing the Milestone 6 `TaskGitWorkspace` flow, with `working_branch`, `task_workspace`, and artifact handling) in both HTTP and stdio paths, or do not advertise mutating tools over MCP until that path exists.
- Add an integration/e2e test that executes an approved mutating tool through `POST /api/v1/mcp` or `run_stdio_server` without manually injecting `repo_dirs`.

Evidence:
- `deps.py:161-168`: `DiffloreMcpServer(settings=settings, db=db, retrieval_service=retrieval_service)` — no `repo_dirs`.
- `server.py:528`: `mcp = DiffloreMcpServer(db=db)` — no `repo_dirs`.
- `server.py:405`: `repo_dir = self._repo_dirs.get(repo_full_name)`; `server.py:424-441` constructs `ToolExecutionContext` without `working_branch`.
- Inline check with production-shaped server and a valid approved `ActionApproval`: `write_file` and `create_branch` both returned `isError: True` with `"error_message": "Isolated repository workspace is required for this operation"`.

## Finding 5

Severity: Minor
Status: Open
Location: src/difflore/mcp/server.py:389; src/difflore/tools/readonly.py:326-344

`_call_tool` unconditionally pops `branch` from arguments for all non-GitHub tools (`raw_branch = arguments.pop("branch", None)`). `get_git_history` declares `branch` as its own validated input field (`GetGitHistoryInput._validate_ref` rejects refs starting with `-` and disallowed characters). The MCP path removes `branch` before Pydantic validation and places the raw value into `ctx.branch_name`, which `run_get_git_history` then uses as `target_ref`. Invalid refs therefore bypass the validator and reach `git log` as ref/option arguments.

Expected:
- Pop `branch` only when it is not a declared field of `spec.input_model` (mirroring the existing `repository` handling), or route the value through `GetGitHistoryInput` validation.
- Add a unit test asserting `get_git_history` rejects a `branch` such as `--all` over MCP.

Evidence:
- `server.py:389`: `raw_branch = arguments.pop("branch", None) if not is_github else None`.
- Inline check: `get_git_history` with `{"repository": "org/alpha", "branch": "--all"}` returned `isError: False` and included commit `91b7140ea6d1b4ed3f0819b77802ad8e30dd6f84|A|...|secret commit` from branch `secret-branch`, although `GetGitHistoryInput._validate_ref` rejects `--all`.

## Finding 6

Severity: Minor
Status: Open
Location: src/difflore/mcp/server.py:264-292; src/difflore/mcp/resources.py:130-195

Scope authorization (`authorize_mcp_tool_call`) is only applied to `tools/call`. `resources/list`, `resources/templates/list`, and `resources/read` do not check that the principal has the `read` scope, so a token configured with only `["write"]` can read workspace resources.

Expected:
- Enforce the `read` (or `admin`) scope for MCP resource operations, failing with an authorization error and audit event when absent.

Evidence:
- `server.py:274-291` dispatches resource methods without calling any authorization helper; `read_mcp_resource` only checks workspace equality and repository ownership.
- Inline check: token with `"scopes": ["write"]` successfully read `difflore://repositories/org/alpha/summary` (no error).

## Finding 7

Severity: Minor
Status: Open
Location: docs/mcp-server.md:98-99; src/difflore/db/models.py:279-313; src/difflore/mcp/resources.py:106-128, 169, 193; src/difflore/mcp/server.py:443-451

`docs/mcp-server.md:99` states that every MCP tool call and resource read persists `ToolExecution` and `AuditEvent` records with `actor_type="mcp"` in PostgreSQL. `AuditEvent` has no `actor_type` column, MCP tool audit rows use `tool_name="mcp:<tool>"` and resource reads write only an `AuditEvent` (no `ToolExecution`), and the MCP-level audit rows for approved tools omit `approval_id`/`approved_by_user_id` (Finding 2).

Expected:
- Correct the documentation to match the implemented audit fields/records, or add the claimed fields/records consistently (and keep it aligned with the threat model audit schema).

Evidence:
- `docs/mcp-server.md:99`; `AuditEvent` columns (`models.py:279-313`) contain no `actor_type`; `_record_resource_audit` only adds `AuditEvent`; `_record_mcp_audit` does not set approval fields on the `mcp:<tool>` row.

## Finding 8

Severity: Minor
Status: Open
Location: src/difflore/mcp/server.py:214-236, 394-405, 507-509; src/difflore/mcp/auth.py:224-255

Cross-workspace tool calls are rejected by `resolve_scoped_repository` (`AuthorizationError`) before `_record_mcp_audit` is called, and `handle_request` only converts `DiffloreError` to a JSON-RPC error without writing an audit event. Denied cross-workspace resource reads are audited (`resources.py:141-145`), but denied cross-workspace tool calls are not, contradicting `docs/mcp-server.md:55` ("Cross-workspace repository or resource access is rejected and logged as an `AuditEvent`") and the exit criterion on equal audit coverage.

Expected:
- Record a denied `AuditEvent` for rejected cross-workspace tool calls (and other pre-execution authorization/validation denials).

Evidence:
- Inline check: workspace A token calling `read_file` with `{"repository": "org/beta", "file_path": "app.py"}` (workspace B repo) returned JSON-RPC error `-32003` and created `0` new `AuditEvent` rows.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Expose approved Difflore tools through an MCP server: FAIL — read-only and GitHub tools work; approved native mutating/git workspace tools still fail for real database-backed repositories because `Repository` has no `remote_url` attribute (Finding 9). Even when `remote_url` is supplied, each mutating call discards its temporary workspace (Finding 10).
- Work item — Define stable MCP tool schemas and resource representations: PASS — schemas/resources unchanged; `resources/read` of `difflore://workspaces/{workspace_id}/repositories` now succeeds with `created_at`.
- Work item — Add authentication, workspace scoping, and authorization to MCP requests: PASS (with Minor Finding 12) — unregistered/cross-workspace GitHub tools are rejected, write-only tokens cannot read resources, and mutating tokens must carry a matching `user_id`. Malformed JSON `MCP_AUTH_TOKENS` still raises an uncaught `JSONDecodeError`.
- Work item — Expose useful resources such as repository summaries, indexed symbols, and recent task reports: PASS — workspace repositories, summary, symbols, and reports resources work and audit.
- Work item — Add GitHub as the only external MCP integration; defer Jira and Postgres connectors: PASS — no deferred connectors added.
- Work item — Normalize external tool errors and preserve provider-specific metadata: PASS — unchanged; unit tests pass.
- Work item — Test MCP interoperability with at least one external LLM client: PASS (offline) — HTTP/stdio e2e tests still pass; no live external client or live GitHub endpoint was exercised.
- Deliverable — Difflore MCP server: PASS (with Findings 9–10) — server, HTTP route, and stdio entrypoint exist; mutating workspace path is broken for real repositories.
- Deliverable — MCP integration test suite: PASS — new `test_mcp_security_scoping_approvals_validation_and_mutating_workspace` covers Findings 1–8; all tests pass. Note: this test masks Finding 9 by assigning the nonexistent `repo_a.remote_url` attribute at `tests/integration/test_mcp_server.py:328`.
- Deliverable — One working external MCP connection: PASS (offline, mocked) — GitHub adapter and external MCP bridge verified with mocked transports.
- Deliverable — Documentation for installing and authenticating the MCP server: PASS (with Minor Finding 11) — `docs/mcp-server.md:38-41` now documents the required `user_id` binding for mutating/external tokens; audit tool-name wording at line 101 is still partially inaccurate.
- Exit criterion — An external MCP-capable client can discover and safely call Difflore tools: FAIL — discovery and read-only tool calls work; approved native mutating/git workspace tools crash on a real `Repository` (Finding 9) and cannot retain changes across calls (Finding 10).
- Exit criterion — Permissions and audit logs apply equally to native and MCP-triggered actions: FAIL — approval and cross-workspace authorization now match native behavior, but a failing mutating call that reaches workspace provisioning (Finding 9) raises outside `_call_tool`'s audited `try` block, so no MCP `AuditEvent` or `ToolExecution` row is written.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters remain default; no secrets committed; tests use fake tokens.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `110 passed, 1 skipped, 2 warnings in 11.49s` (exit 0); skipped test is the pre-existing live-service RQ test
- `docker compose config -q` -> exit 0
- Inline MCP server checks with an in-memory SQLite database (StaticPool) and mocked GitHub transport:
  - workspace A user token `github_get_repository` on `secretcorp/private` -> error `-32602`, 0 GitHub HTTP calls; on `org/beta` (workspace B) -> error `-32003`
  - user A token with `ActionApproval` approved by user B for `github_create_issue_comment` -> `isError: True`, `metadata.error_code == "approval_mismatch"`
  - no-user writer token for `github_create_issue_comment` -> error `-32003`; latest `AuditEvent` `mcp:github_create_issue_comment failed:forbidden`
  - `resources/read` of `difflore://workspaces/{ws_a.id}/repositories` -> success
  - `get_git_history` with `{"branch": "--all"}` -> `isError: True`, `metadata.error_code == "invalid_tool_input"`
  - workspace A token `read_file` on workspace B repo `org/beta` -> error `-32003`; latest `AuditEvent` `mcp:read_file failed:forbidden`
  - real ORM `Repository` loaded from DB: `hasattr(repo, "remote_url")` -> `False`; approved `write_file` -> error `-32603 Internal MCP error: 'Repository' object has no attribute 'remote_url'`; `git_diff` -> same `-32603` error
  - test-only dynamic `repo.remote_url` set (as in the integration test): `write_file` -> `isError: False` (`Wrote 5 bytes to note.txt on branch difflore/mcp-fix`); following `git_diff` -> `isError: False` with `(no diff)` (fresh temporary clone, prior write discarded)
  - `parse_configured_tokens(Settings(_env_file=None, mcp_auth_tokens="[not-json"))` -> uncaught `JSONDecodeError: Expecting value: line 1 column 2 (char 1)`
- `git status --short` -> M08 changes only; no temporary files left by this review; review appended only to `.agents/conversations/M08-mcp-server/review.md`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `_call_tool` now calls `_resolve_repo_for_tool` for all GitHub and native tools when `db` is present (`server.py:407-412`); inline checks reject unregistered (`-32602`) and cross-workspace (`-32003`) GitHub repositories with zero outbound HTTP calls; regression test covers both.
- Finding 2 (from Round 1): Resolved — `server.py:426-428` rejects mutating/external calls when `principal.user_id is None`; `approved_by_user_id` is bound to `principal.user_id` (`server.py:473`); `approval_id` and `approved_by_user_id` are passed to `_record_mcp_audit` (`server.py:522-531`); inline approver-mismatch and no-user checks reject; existing integration test asserts MCP audit approval fields.
- Finding 3 (from Round 1): Resolved — `resources.py:164` now serializes `created_at` instead of nonexistent `is_active`; inline `resources/read` on the workspace repositories URI succeeds; integration test covers it.
- Finding 4 (from Round 1): Open — `TaskGitWorkspace` provisioning was added (`server.py:494-518`), but the production path still fails for real repositories because `server.py:505` reads `repo.remote_url`, which `Repository` does not define (Finding 9). The integration test only passes by assigning `repo_a.remote_url = str(origin_repo)` as a non-persisted Python attribute (`tests/integration/test_mcp_server.py:328`). Additionally, each call discards its workspace so changes do not carry across calls (Finding 10).
- Finding 5 (from Round 1): Resolved — `branch` is popped only when it is not a declared input field (`server.py:402-406`); inline `get_git_history` with `branch="--all"` returns `isError: True` with `invalid_tool_input`; regression test covers it.
- Finding 6 (from Round 1): Resolved — `_dispatch` authorizes `resources/list`, `resources/templates/list`, and `resources/read` with `READ_ONLY` scope and audits denial (`server.py:274-290`); regression test asserts a write-only token gets `-32003` on `resources/read`.
- Finding 7 (from Round 1): Resolved — `docs/mcp-server.md:101` no longer claims `actor_type="mcp"` or resource-read `ToolExecution`; it documents `ToolExecution`/`AuditEvent` for tool calls and `AuditEvent` for resource reads/denials. Residual tool-name wording mismatch is tracked in Finding 11.
- Finding 8 (from Round 1): Resolved — repository resolution, `user_id`, and `approval_id` validation are wrapped in `try/except DiffloreError` that records an `AuditEvent` before re-raising (`server.py:415-448`); inline cross-workspace `read_file` produced `mcp:read_file failed:forbidden`; regression test covers it.

### Findings

## Finding 9

Severity: Major
Status: Open
Location: src/difflore/mcp/server.py:505; src/difflore/db/models.py:104-126; tests/integration/test_mcp_server.py:328

The new MCP mutating-workspace path reads `repo.remote_url`, but the `Repository` model defines no `remote_url` column or attribute. Every approved native mutating/git tool call (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `git_diff`, `open_pull_request`) on a repository loaded from the database raises `AttributeError`, which `handle_request` converts to JSON-RPC `-32603 Internal MCP error`. The integration test hides this by assigning `repo_a.remote_url = str(origin_repo)` as an ad hoc Python attribute, so the production HTTP and stdio paths have no working mutating tool call. Because the exception happens outside `_call_tool`'s audited `try` block, no MCP `AuditEvent` or `ToolExecution` row is written for the failing call.

Expected:
- Derive the clone URL from real model fields (matching `PrService`, for example `f"https://github.com/{repo.full_name}.git"`), or add a persisted `remote_url` field with a database migration if local/custom remotes are intended.
- Make the test use a real persisted/configured field rather than dynamically assigning an attribute that does not exist on the ORM model.
- Ensure failures during workspace provisioning are audited like other MCP tool failures.

Evidence:
- `server.py:505`: `clone_url = repo.remote_url or f"https://github.com/{repo.full_name}.git"`.
- `models.py:104-126`: `Repository` has `workspace_id`, `provider`, `owner`, `name`, `full_name`, `default_branch`, `workspace`, and `branches`; no `remote_url`.
- Inline check with a real ORM repository: `hasattr(repo, "remote_url") -> False`; approved `write_file` returned `{'code': -32603, 'message': "Internal MCP error: 'Repository' object has no attribute 'remote_url'"}`; `git_diff` returned the same error.
- `tests/integration/test_mcp_server.py:328`: `repo_a.remote_url = str(origin_repo)` (attribute assigned only in the test).

## Finding 10

Severity: Major
Status: Open
Location: src/difflore/mcp/server.py:494-518

Even when a clone URL is available, `_call_tool` creates a fresh temporary `TaskGitWorkspace` for each mutating/git tool call and exits the context manager before returning. The workspace is deleted at the end of the call, so a `write_file` or `apply_patch` reports success but its result is discarded. A following `git_diff`, `git_commit`, or `open_pull_request` call gets a new clone from the base branch and cannot see the earlier change. Approved M6-style change bundles therefore cannot be completed through MCP tools; each call has no durable effect (aside from external side effects such as GitHub comments).

Expected:
- Reuse or persist an isolated workspace for the lifetime of the approved task/approval (for example keyed by `approval_id` and stored on the mounted artifact volume, or execute the approved action bundle through the existing `PrService` pipeline), so sequential approved tool calls operate on the same task branch and changes can be inspected, committed, and opened as a PR.
- Alternatively, if mutating tools are intentionally single-step, return the resulting diff/artifact and document that changes are not persisted, rather than reporting plain write success.
- Add a test asserting that a write followed by a diff/commit observes the change.

Evidence:
- `server.py:506-518`: `with TaskGitWorkspace(...) as task_ws: ... result = _run_in_context(task_ws.repo_dir, task_ws)`; `IsolatedGitWorkspace.__exit__` (`src/difflore/rag/git_workspace.py:74-78`) calls `self._temp_dir.cleanup()`.
- Inline check with the test's dynamic `remote_url`: `write_file` returned `isError: False` with `Wrote 5 bytes to note.txt on branch difflore/mcp-fix`; the next `git_diff` call returned `isError: False` with `(no diff)`.

## Finding 11

Severity: Minor
Status: Open
Location: docs/mcp-server.md:101; src/difflore/mcp/server.py:271-290; src/difflore/mcp/resources.py:121

Documentation states that resource denials persist `AuditEvent` records with `tool_name="mcp.resources/read"` or `"mcp.resources/list"`. Scope-denial audits for resource methods are written through `_record_mcp_audit`, which prefixes `f"mcp:{tool_name}"`, producing `mcp:resources/list` and `mcp:resources/read`. Cross-workspace resource read denials use `mcp.resources/read`. The two naming schemes differ from the documentation and from each other.

Expected:
- Use one consistent `tool_name` for resource audits (matching the documentation), or document the exact names actually emitted.

Evidence:
- `server.py:282-289`: `self._record_mcp_audit(..., tool_name=method, ...)` where `_record_mcp_audit` (`server.py:345`) sets `tool_name=f"mcp:{tool_name}"`.
- `resources.py:121`: `tool_name="mcp.resources/read"` in `_record_resource_audit`.
- `docs/mcp-server.md:101`: claims `mcp.resources/read` or `mcp.resources/list`.

## Finding 12

Severity: Minor
Status: Open
Location: src/difflore/mcp/auth.py:59-79

`parse_configured_tokens` calls `json.loads` for JSON-array and JSON-object `MCP_AUTH_TOKENS` values without catching `json.JSONDecodeError`. Malformed JSON configuration raises an uncaught exception during `McpAuthenticator` construction, which turns every MCP HTTP request into an HTTP 500 instead of a fail-closed authentication error (`401`) or a clear startup/configuration error.

Expected:
- Catch malformed JSON token configuration and either raise a clear authorization/configuration error or fail fast at startup; add a unit test for malformed `MCP_AUTH_TOKENS`.

Evidence:
- `auth.py:59` (`data = json.loads(raw)`) and `auth.py:71` (`data = json.loads(raw)`) have no error handling.
- Inline check: `parse_configured_tokens(Settings(_env_file=None, mcp_auth_tokens="[not-json"))` raised `JSONDecodeError: Expecting value: line 1 column 2 (char 1)`.

## Review Round 3

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Expose approved Difflore tools through an MCP server: PASS (with Major Finding 13) — read-only tools, GitHub tools, and approved native mutating/git tools now execute against real ORM `Repository` records; persisted per-approval workspaces keep sequential changes. Reuse is not bound to the approval's workspace/repository/user, which breaks tenant isolation (Finding 13).
- Work item — Define stable MCP tool schemas and resource representations: PASS — schemas/resources unchanged; workspace repositories resource continues to work.
- Work item — Add authentication, workspace scoping, and authorization to MCP requests: FAIL — token authentication, scope checks, and repository scoping work, but MCP workspace reuse can access or poison another workspace's approval workspace by supplying its `approval_id` (Finding 13).
- Work item — Expose useful resources such as repository summaries, indexed symbols, and recent task reports: PASS — all listed resources read successfully and audit with `mcp.resources/read`.
- Work item — Add GitHub as the only external MCP integration; defer Jira and Postgres connectors: PASS — no deferred connectors added.
- Work item — Normalize external tool errors and preserve provider-specific metadata: PASS — unchanged; unit tests pass.
- Work item — Test MCP interoperability with at least one external LLM client: PASS (offline) — HTTP/stdio e2e tests pass; no live external client or live GitHub endpoint was exercised.
- Deliverable — Difflore MCP server: PASS (with Finding 13) — server, HTTP route, stdio entrypoint, and persisted per-approval workspaces exist.
- Deliverable — MCP integration test suite: PASS — 110 tests pass; new tests cover Findings 9–12. No test covers cross-workspace reuse/poisoning of an approval workspace (Finding 13).
- Deliverable — One working external MCP connection: PASS (offline, mocked) — GitHub adapter and external MCP bridge verified with mocked transports.
- Deliverable — Documentation for installing and authenticating the MCP server: PASS — `docs/mcp-server.md` documents `user_id` binding, transports, scopes, tools, resources, and audit behavior.
- Exit criterion — An external MCP-capable client can discover and safely call Difflore tools: FAIL — discovery and calls work, but workspace isolation is not safe when an approval id from another workspace/repository is supplied (Finding 13).
- Exit criterion — Permissions and audit logs apply equally to native and MCP-triggered actions: FAIL — `git_diff` is authorized as a read-only tool and skips `_check_approval` (`mutating_registry.py:70-71`), and MCP provisions/reuses an approval workspace before verifying that the approval belongs to the principal's workspace, repository, and user. Using another workspace's approval id returns that workspace's diff with a `succeeded` audit row under the caller's workspace (Finding 13).
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters remain default; no secrets committed; tests use fake tokens.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `110 passed, 1 skipped, 2 warnings in 11.17s` (exit 0); skipped test is the pre-existing live-service RQ test
- `docker compose config -q` -> exit 0
- Inline MCP server checks with an in-memory SQLite database (StaticPool), two workspaces (A with `org/alpha`, B with `org/beta`), local git origins supplied via `clone_urls`, and `artifact_storage_path` in a temp directory:
  - Finding 9/10: workspace A user token `write_file` on tracked `app.py` -> `isError: False`, `Wrote 6 bytes to app.py on branch difflore/a`; next `git_diff` with same `approval_id` -> `isError: False`, diff contains `-a = 1` / `+a = 2`; persisted file `artifacts/mcp_workspaces/<approval_a.id>/app.py` contains `a = 2`
  - Finding 12: `parse_configured_tokens(Settings(_env_file=None, mcp_auth_tokens="[not-json"))` -> `AuthorizationError: Invalid JSON in MCP_AUTH_TOKENS configuration.`; `McpAuthenticator.authenticate("Bearer x")` with that config -> same `AuthorizationError`
  - Finding 11 (code/test): `server.py:287` passes `audit_tool_name=f"mcp.{method}"`; integration test asserts `AuditEvent.tool_name == "mcp.resources/read"` for a write-only token denial; inline reader resource read succeeded with audit `mcp.resources/read`
  - Finding 13 (cross-tenant read): workspace B writer created a workspace diff in `b.py` with `approval_b`; workspace A reader token called `git_diff` with `{"repository": "org/alpha", "approval_id": "<approval_b id>"}` -> `isError: False`, response contains `diff --git a/b.py b/b.py` and `-b = 1` / `+b = 999`
  - Finding 13 (workspace poisoning): workspace A writer token called `write_file` with `{"repository": "org/alpha", "approval_id": "<fresh approval_b2 id>"}` -> `isError: True`, `approval_mismatch`, but `artifacts/mcp_workspaces/<approval_b2.id>` was created containing `.git` and `app.py` from workspace A's repository; workspace B writer then called `write_file` with `approval_b2` -> `isError: False`, `Wrote 7 bytes to app.py on branch difflore/b2`; `artifacts/mcp_workspaces/<approval_b2.id>/app.py` contains `from B`, and `origin_b` has no `app.py`
- `git status --short` -> M08 changes only; no temporary files left by this review; review appended only to `.agents/conversations/M08-mcp-server/review.md`

### Prior Findings Status
- Finding 4 (from Round 1): Resolved — MCP workspace provisioning no longer reads nonexistent `repo.remote_url`; it uses explicit `clone_urls` or a GitHub URL, and persisted workspaces let approved native mutating/git tools execute through the server. Inline sequential `write_file` -> `git_diff` works on a real ORM repository.
- Finding 9 (from Round 2): Resolved — `server.py:540-548` derives the clone URL from `self._clone_urls.get(repo.full_name) or f"https://github.com/{repo.full_name}.git"`; test uses `clone_urls` instead of an ad hoc attribute; provisioning failures are now wrapped in audited `try/except` blocks (`server.py:538-576`).
- Finding 10 (from Round 2): Resolved — `_get_or_create_task_workspace` keeps each approval's workspace under `artifact_storage_path/mcp_workspaces/<approval.id>` and reuses it (`server.py:373-403`); inline `write_file` then `git_diff` with the same `approval_id` returns the persisted diff; integration test asserts `x = 2` appears in the diff.
- Finding 11 (from Round 2): Resolved — resource scope-denial audits now pass `audit_tool_name=f"mcp.{method}"` (`server.py:287`), producing `mcp.resources/read` / `mcp.resources/list` / `mcp.resources/templates/list`; integration test asserts `mcp.resources/read` denial audit.
- Finding 12 (from Round 2): Resolved — `parse_configured_tokens` catches `json.JSONDecodeError` and invalid JSON shapes and raises `AuthorizationError` (`auth.py:59-82`); `McpAuthenticator` stores the configuration error and raises `AuthorizationError` on authenticate (`auth.py:116-133`); inline checks confirm; unit tests cover malformed JSON.

### Findings

## Finding 13

Severity: Major
Status: Open
Location: src/difflore/mcp/server.py:373-403, 466-473, 540-548; src/difflore/tools/mutating_registry.py:70-71

MCP workspace provisioning uses `approval_id` from tool arguments to select `artifact_storage_path/mcp_workspaces/<approval.id>` and reuses that directory whenever it contains `.git`. `_call_tool` loads `ActionApproval` by UUID without checking that it belongs to `principal.workspace_id`, `repo.id`, or `principal.user_id`, and before checking status/expiry. `needs_task_ws` then provisions or reuses the workspace before `_check_approval` runs. This breaks tenant isolation in two ways:

1. Cross-workspace read: a reader token in workspace A can call `git_diff` (classified `READ_ONLY`, so `_check_approval` returns `None`) with workspace B's `approval_id` and any workspace A repository. The persisted workspace directory for the approval contains B's repo clone, so the call returns B's repository diff while `ctx` and audit events are attributed to workspace A.
2. Workspace poisoning: a workspace A writer token can call a mutating tool with workspace B's `approval_id` and its own repository. `_get_or_create_task_workspace` clones A's repository into `mcp_workspaces/<B approval id>` before `_check_approval` rejects the call with `approval_mismatch`. When workspace B later uses its approval, the server reuses that directory (A's repository clone) and B's `write_file` succeeds against A's code; the directory has no ownership check to detect this.

Expected:
- Validate the `ActionApproval` against the authenticated principal before using it for any workspace operation: matching `workspace_id`, `repository_id`, `approved_by_user_id` (the principal `user_id`), `status == "approved"`, and not expired. Fail closed and audit the denial (including for `READ_ONLY` `git_diff`/`open_pull_request` paths that depend on an approval).
- Bind persisted workspaces to their approval/workspace/repository (for example with a metadata marker file storing `approval_id`, `workspace_id`, and `repository_id`, or re-clone when it mismatches) so an existing directory cannot be reused by a different workspace or repository.
- Add regression tests: (a) workspace A token with workspace B's `approval_id` is rejected for `git_diff` and mutating tools, with an `AuditEvent`; (b) workspace A cannot create or reuse `mcp_workspaces/<B approval id>`, and B's subsequent write still lands in B's repository.

Evidence:
- `server.py:472`: `approval_rec = self._db.get(ActionApproval, approval_uuid)` — no workspace/repo/user/status/expiry check.
- `server.py:382-393`: `ws_dir = Path(...)/ "mcp_workspaces" / str(approval.id)`; if `(ws_dir / ".git").exists()`, the function sets `task_ws.repo_dir = ws_dir` and returns it without checking ownership or repository.
- `server.py:540-548`: `needs_task_ws` provision/reuse happens before `_run_in_context`/`_check_approval`.
- `mutating_registry.py:70-71`: `if spec.action_class == ActionClass.READ_ONLY: return None`.
- Inline cross-workspace read: workspace A reader `git_diff` with `{"repository": "org/alpha", "approval_id": "<approval_b>"}` returned `isError: False` and `diff --git a/b.py b/b.py ... -b = 1 ... +b = 999`.
- Inline poisoning: workspace A writer `write_file` with workspace B's fresh `approval_b2` returned `approval_mismatch`, but created `artifacts/mcp_workspaces/<approval_b2.id>` containing `.git` and A's `app.py`; workspace B's subsequent `write_file` with `approval_b2` returned `isError: False` (`Wrote 7 bytes to app.py on branch difflore/b2`), wrote `from B` into that A-repository clone, and `origin_b` has no `app.py`.

## Review Round 4

Status: APPROVED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Expose approved Difflore tools through an MCP server: PASS — read-only, GitHub, and approved mutating/git tools execute against real database repositories; per-approval workspaces persist changes across sequential calls and are tenant-bound.
- Work item — Define stable MCP tool schemas and resource representations: PASS — `McpToolSchema`, `McpResource`, `McpResourceTemplate`, and `NormalizedToolError` are exposed and regression-tested.
- Work item — Add authentication, workspace scoping, and authorization to MCP requests: PASS — fail-closed Bearer auth, scope checks, repository scoping, and approval validation (`workspace_id`, `repository_id`, status, expiry, and approver for mutating/external tools) are enforced; cross-workspace approval reuse and workspace poisoning are blocked and audited.
- Work item — Expose useful resources such as repository summaries, indexed symbols, and recent task reports: PASS — `repositories`, `summary`, `symbols`, and `reports` resources work with workspace isolation and `AuditEvent` logging.
- Work item — Add GitHub as the only external MCP integration; defer Jira and Postgres connectors: PASS — only `GitHubMcpAdapter` and `github_*` tools are present; no deferred connectors.
- Work item — Normalize external tool errors and preserve provider-specific metadata: PASS — HTTP/exception normalization preserves `github_request_id`, `rate_limit_remaining`, `rate_limit_reset`, `retry_after`, `documentation_url`, and provider errors; unit tests pass.
- Work item — Test MCP interoperability with at least one external LLM client: PASS (offline) — HTTP (`TestClient`) and stdio (`StringIO`) JSON-RPC handshakes, notifications, `tools/list`, `tools/call`, and `resources/*` are covered by e2e tests; no live external client or live GitHub endpoint was exercised.
- Deliverable — Difflore MCP server: PASS — `DiffloreMcpServer`, `POST /api/v1/mcp`, `difflore-mcp` stdio entrypoint, resources, and persisted per-approval workspaces exist.
- Deliverable — MCP integration test suite: PASS — unit, integration, and e2e tests exist; `111 passed, 1 skipped`; new `test_mcp_cross_workspace_approval_isolation_and_poisoning` covers cross-workspace approval and poisoning paths.
- Deliverable — One working external MCP connection: PASS (offline, mocked) — GitHub adapter REST calls and the external MCP JSON-RPC bridge are verified with `httpx.MockTransport`.
- Deliverable — Documentation for installing and authenticating the MCP server: PASS — `docs/mcp-server.md` covers install, HTTP/stdio transports, fail-closed `MCP_AUTH_TOKENS` formats, `user_id` binding, roles/scopes, tools, resources, client config, and audit behavior.
- Exit criterion — An external MCP-capable client can discover and safely call Difflore tools: PASS — discovery and all exposed tool classes work with workspace, repository, scope, and approval isolation; denied cross-workspace approvals are audited and create no workspace state. Live external client testing was not exercised.
- Exit criterion — Permissions and audit logs apply equally to native and MCP-triggered actions: PASS — MCP tool calls run through the same registries, `ActionApproval` validation, `ToolExecution`, and `AuditEvent` persistence; denials (scope, cross-workspace repository, cross-workspace approval, missing/expired/mismatched approval) are audited.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters remain default; `.env.example` placeholder-only; tests use fake tokens.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `112 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `111 passed, 1 skipped, 2 warnings in 11.21s` (exit 0); skipped test is the pre-existing live-service RQ test
- `docker compose config -q` -> exit 0
- Inline MCP server checks with an in-memory SQLite database (StaticPool), workspaces A (`org/alpha`) and B (`org/beta`), local git origins via `clone_urls`, and temp `artifact_storage_path`:
  - workspace A token with workspace B's `approval_b` calling `git_diff` with `{"repository": "org/alpha", "approval_id": "<approval_b>"}` -> error `-32003 forbidden`, `Approval does not belong to the authenticated workspace.`
  - after that denial: `artifacts/mcp_workspaces/<ws_b>/<approval_b>` exists `False`, `artifacts/mcp_workspaces/<ws_a>/<approval_b>` exists `False`; latest `AuditEvent` is `mcp:git_diff failed:forbidden` with `workspace_id` = workspace A
  - workspace A token `write_file` with workspace B's `approval_b` -> error `-32003`; no workspace directories created for `approval_b`
  - workspace B token `write_file` with `approval_b` -> `isError: False`, `Wrote 6 bytes to b.py on branch difflore/b`; `artifacts/mcp_workspaces/<ws_b>/<approval_b>/b.py` contains `b = 2`; sidecar meta is `{'approval_id': <approval_b>, 'workspace_id': <ws_b>, 'repository_id': <repo_b>}`
- `git status --short` -> M08 changes only; no temporary files left by this review; review appended only to `.agents/conversations/M08-mcp-server/review.md`

### Prior Findings Status
- Finding 13 (from Round 3): Resolved — `server.py:458-493` validates the `ActionApproval` inside the audited `try` block before provisioning or execution: record existence, `workspace_id == principal.workspace_id`, `repository_id == repo.id`, `status == "approved"`, non-expiration, and approver match for mutating/external tools. `server.py:373-405` scopes workspaces under `mcp_workspaces/<approval.workspace_id>/<approval.id>` and verifies `<ws_dir>.meta.json` (`approval_id`, `workspace_id`, `repository_id`) on reuse, raising `AuthorizationError` on missing/invalid/mismatched metadata. Inline checks confirm workspace A is denied with `-32003` and audit; no workspace directory is created on denial; workspace B's write succeeds in B's own repository. New integration test `test_mcp_cross_workspace_approval_isolation_and_poisoning` passes.

### Findings

No open findings.
