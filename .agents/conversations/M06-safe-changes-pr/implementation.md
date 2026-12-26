## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M06-safe-changes-pr
- **Scope / Findings Addressed:** Initial milestone implementation for Milestone 6 (Safe code changes, tests, branches, and `/pr`).

### Completed Work
- `src/difflore/db/models.py`: Added `ActionApproval` ORM model (`action_approvals` table) to persist pending/approved/rejected/executed/failed change bundles, working branches, and execution results.
- `src/difflore/core/config.py`: Added Milestone 6 settings (`github_api_base_url`, `pr_test_timeout_seconds`, `pr_test_max_memory_mb`, `pr_test_max_cpu_seconds`, `pr_tool_max_output_bytes`, `pr_push_enabled`).
- `src/difflore/pr/__init__.py`: Created `difflore.pr` package.
- `src/difflore/pr/workspace.py`: Implemented `TaskGitWorkspace` (extending `IsolatedGitWorkspace`) and `validate_working_branch_name` for per-task isolated clones, working-branch enforcement, commits, and working-branch-only pushes.
- `src/difflore/pr/github.py`: Implemented `GitHubClient.create_pull_request` using `httpx.Client` against GitHub REST API v3.
- `src/difflore/tools/base.py`: Extended `ToolExecutionContext` with `approval_id`, `approved_by_user_id`, `working_branch`, `task_workspace`, and `github_client`.
- `src/difflore/tools/mutating.py`: Implemented the 7 Milestone 6 tools (`write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`, `open_pull_request`) with working-branch/path-safety checks, command allowlists, timeouts, `RLIMIT_AS`/`RLIMIT_CPU` resource limits, and secret/network-restricted test environments.
- `src/difflore/tools/mutating_registry.py`: Implemented `MutatingToolRegistry` and `build_mutating_tool_registry`, enforcing explicit `ActionApproval` verification for all `MUTATING` and `EXTERNAL_SIDE_EFFECT` tools and persisting `AuditEvent` + `ToolExecution` records for every invocation (including rejected unapproved calls).
- `src/difflore/pr/service.py`: Implemented `PrService` (`propose_change`, `approve_and_execute`, `get_proposal`) with static diff validation, pre-change and post-change test execution, artifact storage (`proposed.diff`, `test_before.txt`, `applied.diff`, `test_after.txt`), abort-before-commit on test failure, and rollback guidance.
- `src/difflore/api/schemas.py`: Added `PrProposeRequest`, `PrProposeResponse`, `PrApproveRequest`, `PrApproveResponse`, and `PrStatusResponse`.
- `src/difflore/api/routes/v1/pr.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/deps.py`: Added `POST /api/v1/pr/propose`, `POST /api/v1/pr/{proposal_id}/approve`, and `GET /api/v1/pr/{proposal_id}`, plus `get_github_client` and `get_pr_service` dependency providers.
- `src/difflore/bot/discord_bot.py`: Added `build_pr_command_definition`, `format_discord_pr_reply`, registered `/pr` in `register_commands`, and handled `/pr` in `handle_interaction`.
- `README.md`: Documented Milestone 6 `/api/v1/pr/propose`, `/api/v1/pr/{proposal_id}/approve`, and Discord `/pr`.
- `tests/unit/test_mutating_tools_and_approval.py`: Added 5 unit tests covering unapproved tool rejection + audit logging, protected-branch & path-traversal rejection, `run_tests` allowlist & secret isolation, `GitHubClient` & Discord `/pr` formatting, and `TaskGitWorkspace` branch isolation.
- `tests/integration/test_pr_service.py`: Added integration test covering `PrService.propose_change`, `approve_and_execute` against a bare Git remote with mocked GitHub API, artifact capture, `AuditEvent` persistence, and abort-on-test-failure leaving `main` untouched.
- `tests/e2e/test_pr_api_e2e.py`: Added end-to-end API + Discord `/pr` test for `/api/v1/pr/propose`, `/api/v1/pr/{proposal_id}/approve`, and `GET /api/v1/pr/{proposal_id}`.

### Verification Checks Run
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `7 passed, 2 warnings in 4.75s` (exit 0)
- `.venv/bin/pytest tests -q` -> `80 passed, 1 skipped, 2 warnings in 8.96s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py` because live `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset)
- `.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests` -> `All checks passed!` / `94 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0

### Assumptions & Tradeoffs
- `run_tests` maps `pytest` and `python -m pytest` to `[sys.executable, "-m", "pytest", ...]` so test execution works reliably inside virtual environments without requiring `.venv/bin` on `PATH`, while stripping sensitive environment variables (`GITHUB_TOKEN`, etc.) and setting offline flags (`DIFFLORE_TEST_OFFLINE=1`, `PIP_NO_INDEX=1`, `NO_PROXY=*`).
- Integration and e2e tests exercise `GitHubClient` with `httpx.MockTransport` and `DeterministicLLMAdapter` to avoid external network/paid SaaS dependencies.

### Known Issues / Notes for Reviewer
- Live GitHub API PR creation and live Discord Gateway `/pr` interaction were not exercised against external production services in this offline environment.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M06-safe-changes-pr
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1 through 9.

### Completed Work
- `migrations/versions/0003_action_approvals.py`: Added Alembic migration creating `action_approvals` with all columns, foreign keys, and indexes (Finding 1).
- `src/difflore/db/models.py`, `src/difflore/core/config.py`: Added `commit_sha`, `conversation_id`, and `expires_at` to `ActionApproval`, plus `pr_approval_ttl_seconds` setting (Finding 2).
- `src/difflore/tools/mutating_registry.py`: Made `_check_approval` fail-closed when `ctx.db is None`, enforced single-use (`status == "approved"`), checked `expires_at` TTL, and bound tool arguments (`workspace_id`, `repository_id`, `working_branch`, `diff_sha256`, `touched_files`, `test_command`, `commit_message`, `head_branch`, `base_branch`) to the approved `ActionApproval` bundle (Finding 2).
- `src/difflore/tools/mutating.py`: Isolated `HOME`/`XDG_*` to a temporary directory and injected a `sitecustomize.py` socket guard blocking `AF_INET`/`AF_INET6` `connect`/`bind`/`create_connection` during `run_tests` (Finding 3); added staged-diff secret scanning and `allowed_files` staging in `run_git_commit` (Finding 6); enforced `head_branch == active_branch`, `GITHUB_TOKEN` push passthrough, and failure when push is disabled without a mock client in `run_open_pull_request` (Finding 9).
- `src/difflore/pr/workspace.py`: Added `scan_diff_for_secrets` and `allowed_files` staging to `TaskGitWorkspace.commit_changes` (Finding 6) and ephemeral `GIT_ASKPASS` HTTPS token authentication to `TaskGitWorkspace.push_working_branch` (Finding 5).
- `src/difflore/pr/service.py`, `src/difflore/api/routes/v1/pr.py`: Enforced proposal expiry, explicit user identity, and workspace owner/`WorkspaceMembership` authorization on `approve_and_execute`; added `workspace_id` scoping to `get_proposal` (Findings 2, 7).
- `src/difflore/bot/discord_bot.py`: Updated `format_discord_pr_reply` with touched files and test command summary, added `build_pr_approval_components` (`Approve & Run Tests` / `Reject` buttons), and handled Discord `type=3` button interactions with interim status update and final PR result (Finding 4).
- `.env.example`, `README.md`: Added Milestone 6 settings placeholders to `.env.example` and documented `GET /api/v1/pr/{proposal_id}`, `GITHUB_TOKEN`, and Discord `/pr` approval buttons in `README.md` (Finding 8).
- `tests/unit/test_mutating_tools_and_approval.py`, `tests/integration/test_pr_service.py`, `tests/e2e/test_pr_api_e2e.py`: Expanded tests to cover fail-closed no-DB rejection, argument binding, expiry, single-use, network socket blocking, secret commit blocking, unauthorized user rejection, workspace-scoped lookup, and Discord `/pr` button approval.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations && .venv/bin/ruff format --check src tests migrations && docker compose config -q` -> `All checks passed!` / `98 files already formatted` / exit 0
- `DATABASE_URL=sqlite:////tmp/difflore_m6_alembic_check.db .venv/bin/alembic upgrade head` -> upgraded `0001_initial_schema` -> `0002_ingestion_and_chunks` -> `0003_action_approvals` (exit 0)
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `8 passed, 2 warnings in 5.34s` (exit 0)
- `.venv/bin/pytest tests -q` -> `81 passed, 1 skipped, 2 warnings in 9.16s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- `run_tests` enforces outbound network blocking via an injected `sitecustomize.py` socket guard and isolated temporary `HOME`, which works reliably across unprivileged containers/sandboxes without requiring `CAP_SYS_ADMIN` for `unshare -n`.
- `TaskGitWorkspace.push_working_branch(token=...)` uses an ephemeral `GIT_ASKPASS` script deleted immediately in `finally` rather than persisting credentials into `.git/config`.

### Known Issues / Notes for Reviewer
- Live GitHub HTTPS push and live Discord Gateway `/pr` button interactions were not exercised against external production services in this offline environment.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M06-safe-changes-pr
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 1, 2, 3, and 4.

### Completed Work
- `src/difflore/tools/mutating.py`: Replaced the Python-only `sitecustomize.py` monkeypatch with a Linux kernel `seccomp-BPF` filter (`_install_seccomp_network_filter` via `prctl(PR_SET_NO_NEW_PRIVS)` + `prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER)`) blocking `socket(AF_INET, ...)` and `socket(AF_INET6, ...)` with `EACCES` across all child/grandchild processes and runners (`python -I`, UDP `SOCK_DGRAM`, Node.js); validated `allowed_files` via `resolve_safe_repo_path` in `run_git_commit` (Findings 1, 3).
- `src/difflore/pr/workspace.py`: Validated `allowed_files` via `resolve_safe_repo_path` in `TaskGitWorkspace.commit_changes` before `git add` (Finding 1).
- `src/difflore/tools/mutating_registry.py`: Added `conversation_id`, `commit_sha`, and `git_commit` `allowed_files` vs `touched_files_json` verification to `_check_approval` (Finding 1).
- `src/difflore/pr/service.py`, `src/difflore/api/schemas.py`, `src/difflore/api/routes/v1/pr.py`, `README.md`: Added `conversation_id` propagation to `PrProposeRequest`/`PrProposeParams`/`ActionApproval` and `ToolExecutionContext` (Finding 1); made `workspace_id` required on `GET /api/v1/pr/{proposal_id}` and `PrService.get_proposal` so unscoped status lookups fail closed (Finding 4).
- `migrations/versions/0001_initial_schema.py`: Reverted the unrelated formatting-only line wraps introduced in Round 2 (Finding 2).
- `tests/unit/test_mutating_tools_and_approval.py`, `tests/e2e/test_pr_api_e2e.py`: Added tests proving UDP `SOCK_DGRAM.sendto` and `python -I` socket bypasses fail under `run_tests`, verifying `conversation_id`/`commit_sha`/`allowed_files` rejection, and verifying `GET /api/v1/pr/{proposal_id}` fails closed (`422`/`404`) without a matching `workspace_id`.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations/versions/0003_action_approvals.py && .venv/bin/ruff format --check src tests migrations/versions/0003_action_approvals.py && docker compose config -q` -> `All checks passed!` / `95 files already formatted` / exit 0
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `8 passed, 2 warnings in 5.41s` (exit 0)
- `.venv/bin/pytest tests -q` -> `81 passed, 1 skipped, 2 warnings in 9.70s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- The kernel `seccomp-BPF` filter targets Linux (`x86_64` and `aarch64`) where `prctl(PR_SET_SECCOMP)` is permitted, which works in unprivileged containers/sandboxes where `unshare -n` is blocked.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M06-safe-changes-pr
- **Scope / Findings Addressed:** Addresses Review Round 3 Findings 1 and 2.

### Completed Work
- `src/difflore/core/config.py`, `.env.example`: Raised default `pr_test_max_memory_mb` (`PR_TEST_MAX_MEMORY_MB`) from `1024` to `4096` so allowlisted Node/V8 runners (`npm test`, `npx vitest`, `npx jest`) can initialize under `RLIMIT_AS` with default settings (Finding 1).
- `src/difflore/tools/mutating.py`: Added `_require_seccomp_support()` preflight in `run_run_tests` to fail closed with `ServiceUnavailableError` on unsupported platforms/architectures, and updated `_install_seccomp_network_filter()` to `os._exit(126)` on any `prctl` failure so the test command never runs without network isolation (Finding 2).
- `tests/unit/test_mutating_tools_and_approval.py`: Added `test_run_tests_npm_with_default_settings_and_network_blocked` (verifying `npm test` succeeds under default `Settings()` while Node `net.connect` is blocked with `EACCES`) and an unavailable-seccomp test asserting `run_tests` fails closed with `service_unavailable` (Findings 1, 2).

### Verification Checks Run
- `.venv/bin/ruff format src tests migrations/versions/0003_action_approvals.py && .venv/bin/ruff check src tests migrations/versions/0003_action_approvals.py && docker compose config -q` -> `All checks passed!` / `95 files already formatted` / exit 0
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `9 passed, 2 warnings in 5.34s` (exit 0)
- `.venv/bin/pytest tests -q` -> `82 passed, 1 skipped, 2 warnings in 9.57s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py`)

### Assumptions & Tradeoffs
- Default `pr_test_max_memory_mb=4096` reserves 4 GB virtual address space (`RLIMIT_AS`), which accommodates Node/V8 pointer-compression tables while still bounding runaway test allocations.

### Known Issues / Notes for Reviewer
- None.
