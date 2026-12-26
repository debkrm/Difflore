## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Isolated repository workspaces per task: PASS — `TaskGitWorkspace` creates a temporary clone; unit/integration/e2e tests verify the source repo `main` is unchanged after success and failure.
- Work item — Implement mutating tools (`write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`, `open_pull_request`): PASS (with Findings 2, 3, 6, 9) — all seven tools are registered in `build_mutating_tool_registry`.
- Work item — Require explicit user confirmation before each high-impact action or approved action bundle: FAIL — API propose/approve exists, but the approval gate fails open without a DB session and does not bind tool arguments to the approved bundle (Finding 2); Discord has no approval gate (Finding 4).
- Work item — Restrict writes to the selected repository and working branch: PASS (with Finding 2) — path containment, `.git`/secret-file blocking, protected-branch rejection, and working-branch checks are tested; the approval check does not validate `workspace_id`/`working_branch`.
- Work item — Command allowlists, timeouts, resource limits, and network restrictions for test execution: FAIL — allowlist, timeout, `RLIMIT_CPU`/`RLIMIT_AS` exist; no network restriction is enforced (Finding 3).
- Work item — Run tests before and after changes where practical: PASS — `test_before.txt` and `test_after.txt` artifacts and pass flags are produced and asserted.
- Work item — Capture test output, patch artifacts, commit metadata, and PR URL: PASS — `proposed.diff`, `applied.diff`, `test_before.txt`, `test_after.txt`, `commit_sha`, and `pr_url` are stored/returned.
- Work item — Rollback guidance and failed tasks leave original branch untouched: PASS — `_build_rollback_guidance` returned; failed post-change test run aborts before commit/PR; integration/e2e verify `main` is untouched.
- Work item — Implement `/pr` for a narrow task type: PASS (with Finding 4) — retry-logic workflow works in API/service tests; Discord `/pr` cannot complete approval.
- Deliverable — End-to-end approved change workflow: FAIL — works offline with local bare remote and mocked GitHub API, but push authentication is missing for GitHub HTTPS (Finding 5) and the Discord approval path is incomplete (Finding 4).
- Deliverable — Pull request creation through GitHub API: PASS — `GitHubClient.create_pull_request` POSTs to `/repos/{owner}/{repo}/pulls` and is covered by `httpx.MockTransport` tests; live GitHub was not exercised.
- Deliverable — Audit trail for every file write, command, commit, and external API call: PASS (with Finding 2) — `MutatingToolRegistry` persists `ToolExecution` and `AuditEvent` for success, failure, and rejected calls; arguments and target are redacted.
- Deliverable — Stored artifacts for diffs and test reports: PASS — artifacts written via `LocalArtifactStorage`; tests assert `storage.exists(ref)`.
- Schema / migration consistency for new `action_approvals` table: FAIL — no Alembic migration exists for `action_approvals` (Finding 1).
- Exit criterion — User can approve a change, watch tests run, receive a PR link: FAIL — API approval returns test flags and mocked PR URL; Discord cannot approve and live push path lacks credentials (Findings 4, 5).
- Exit criterion — Unapproved write, commit, or PR actions are rejected: FAIL — rejected when a DB session is present, but the registry fails open with `ctx.db is None`, and approved-record arguments are not verified against the approved bundle (Finding 2).
- Exit criterion — Failed agent run cannot corrupt primary branch: PASS — mutations run in a temp clone on a new branch; verified `main` SHA unchanged on both success and post-test failure.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces (Slack, Jira, MCP, fine-tuning) added; local adapters remain default; tests use fake tokens only; `.env.example` stays placeholder-only (see Finding 8 for missing new M6 settings).

### Independent Verification Runs
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `7 passed, 2 warnings in 4.11s` (exit 0)
- `.venv/bin/pytest tests -q` -> `80 passed, 1 skipped, 2 warnings in 7.33s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py` (live service env vars unset)
- `.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests` -> `All checks passed!` / `94 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- Inline Python check comparing `Base.metadata.tables` with `migrations/versions/0001_initial_schema.py` + `0002_ingestion_and_chunks.py` -> `TABLES: 14 MISSING FROM MIGRATIONS: ['action_approvals']`
- Inline `/tmp` script (removed after run) with SQLite DB and temp Git repo:
  - `ctx.db=None`, random `approval_id`/`approved_by_user_id` -> `NODB_CREATE_BRANCH: True`, `NODB_WRITE_OK: True exists: True`
  - Approved record with `working_branch="difflore/approved"`, `workspace_id=ws.id`; call with different `workspace_id` and different branch/diff -> `WRONG_WORKSPACE_CREATE_BRANCH: True`, `APPLY_UNAPPROVED_DIFF_OK: True app.py= z = 999`
  - `run_tests` executing a test that binds/connects a TCP socket -> `RUN_TESTS_SOCKET_OK: True` (`1 passed`)
  - `HAS_EXPIRES_AT: False` on `ActionApproval`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: migrations/versions/; src/difflore/db/models.py:424-466

`ActionApproval` (`action_approvals` table) was added to the ORM but no Alembic migration was added. The API container starts with `alembic upgrade head && exec uvicorn ...` (`docker/Dockerfile.api:22`), so on a migrated PostgreSQL database the `/pr` endpoints will fail with a missing-table error. All 13 other model tables exist in migrations 0001/0002.

Expected:
- Add a new Alembic migration (revision after `0002_ingestion_and_chunks`) that creates `action_approvals` with its columns, foreign keys (`workspaces`, `repositories`, `users`), and indexes matching the model.
- Verify `alembic upgrade head` includes the table, consistent with the Milestone 1 "Database schema and migrations" deliverable.

Evidence:
- `git status` shows no new files under `migrations/versions/`; `ls migrations/versions` -> `0001_initial_schema.py`, `0002_ingestion_and_chunks.py`.
- Inline table comparison output: `TABLES: 14 MISSING FROM MIGRATIONS: ['action_approvals']`.
- `grep -rn "action_approvals" migrations` -> no matches (exit 1).
- `docker/Dockerfile.api:22`: `CMD ["sh", "-c", "alembic upgrade head && exec uvicorn difflore.api.main:app --host 0.0.0.0 --port 8000"]`.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/tools/mutating_registry.py:62-99; src/difflore/db/models.py:424-466; src/difflore/pr/service.py:334-500

The approval gate does not fail closed and does not bind tool calls to the approved action bundle.

1. Fail-open without a DB session: `_check_approval` only queries `ActionApproval` inside `if ctx.db is not None`. With `ctx.db is None`, any non-None `approval_id` and `approved_by_user_id` pass the check, so `create_branch`/`write_file`/`apply_patch`/`git_commit` execute without any persisted approval.
2. No argument binding: even with a DB session, `_check_approval` verifies only `repository_id` and `approved_by_user_id`. It does not check `workspace_id`, `working_branch`, approved diff hash (`action_bundle_json["diff_sha256"]`), approved test command, base/head branch, or approved paths. An approved record for diff A + branch X allowed a different workspace, a different branch, and a different diff to be applied.
3. No expiry/TTL and no `conversation_id`/`commit_sha` binding on `ActionApproval`; the PRD §4.1 approval contract requires binding to `workspace_id`, `repository_id`, base/task branch, `commit_sha`, `conversation_id`, `requested_by_user_id`, action bundle summary, and `expires_at`, plus exact hash match between approved diff/command and tool arguments (`docs/threat-model.md` §4.1, TM-06).
4. `_check_approval` accepts `status in {"approved", "executed"}`, so an already-executed approval remains reusable for later tool calls.

Expected:
- Fail closed when `ctx.db` is `None` for mutating/external-side-effect tools.
- Verify approval fields match the call context: `workspace_id`, `repository_id`, `working_branch`, and a hash/equality check of the diff, test command, and PR head/base against the stored approved bundle; reject with an audit outcome for mismatch/expiry/denial.
- Persist `expires_at` (bounded TTL), `conversation_id`, and pinned `commit_sha` on `ActionApproval`; treat expired approvals as rejected.
- Make approved execution single-use (status transition) so an executed approval cannot be reused.
- Add unit tests covering no-DB fail-closed behavior, expired approval, wrong workspace/branch, and differing diff/command arguments.

Evidence:
- `mutating_registry.py:75`: `if ctx.db is not None:` guards the whole record lookup/status/user verification.
- `mutating_registry.py:79`: `if record.status not in {"approved", "executed"}:`.
- Inline `/tmp` run: `NODB_CREATE_BRANCH: True`, `NODB_WRITE_OK: True exists: True`; `WRONG_WORKSPACE_CREATE_BRANCH: True`; `APPLY_UNAPPROVED_DIFF_OK: True app.py= z = 999` where the stored `proposed_diff` changed `x = 1` to `y = 2`, not `z = 999`.
- `ActionApproval` model fields (`models.py:424-466`) contain no `expires_at`, `conversation_id`, or `commit_sha`.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/tools/mutating.py:233-310

`run_tests` has no network restriction (work item: "network restrictions for test execution"; `docs/threat-model.md` TM-04: "disabled/restricted network access during test runs"). `_build_isolated_test_env` only sets advisory environment variables (`NO_PROXY=*`, `DIFFLORE_TEST_OFFLINE=1`, `PIP_NO_INDEX=1`, `NPM_CONFIG_OFFLINE=true`), which do not stop repository test code from opening sockets or sending outbound traffic. The child process also inherits `HOME`, so files such as `~/.netrc`, `~/.gitconfig`, or `~/.ssh` remain readable by untrusted repository test code.

Expected:
- Enforce network isolation for the test process (for example network namespace / blocked socket syscalls / sandbox runner) rather than relying on env flags, or otherwise guarantee outbound network is unavailable.
- Do not expose host credential directories via `HOME` (use an empty temporary home or read-only isolated directory).
- Add a test that proves outbound socket access is blocked (not only that the env flags are set).

Evidence:
- `mutating.py:236-243`: allowed env keys `("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR", "VIRTUAL_ENV")`; only offline env vars are added.
- `mutating.py:265-277`: `subprocess.run(tokens, cwd=..., env=..., preexec_fn=...)` with no network namespace or socket restriction.
- Inline `/tmp` run: test inside `run_tests` executed `socket.socket().bind(...)` and a connect attempt -> `RUN_TESTS_SOCKET_OK: True`.

## Finding 4

Severity: Major
Status: Open
Location: src/difflore/bot/discord_bot.py:127-154, 276-307

The Discord `/pr` flow has no approval gate. `handle_interaction` creates a proposal via `POST /api/v1/pr/propose` and posts a message instructing the user to call `POST /api/v1/pr/{proposal_id}/approve` from outside Discord; there is no Discord button/modal or approval interaction, and no confirmation summary of touched files and commands to run. There is also no progress or "watch tests run" stream. The PRD `/pr` contract (`docs/prd.md:113-133`) requires: "Proposes an explicit action bundle / patch plan and pauses at an Approval Gate (Discord button + confirmation summary showing target repo, branch, files to touch, and commands to run)"; the ADR lists approval buttons; Milestone 6 exit criterion requires a user to approve a change, watch tests run, and receive a PR link.

Expected:
- Show the confirmation summary (target repo, base/working branch, touched files, allowlisted test command) at the approval gate.
- Provide a Discord approval/rejection interaction (button or modal component) that calls the approve endpoint and returns test outcome and PR URL in Discord, or otherwise complete the approval path in the chat surface.
- Surface test execution status to the approving user (SSE progress or status updates) rather than only a synchronous API response.

Evidence:
- `discord_bot.py:144-152`: reply text includes only `Approve via POST /api/v1/pr/{proposal_id}/approve with approved: true.` and a diff preview; it omits touched files and commands.
- `discord_bot.py:276-307`: the `pr` branch posts propose and patches the reply; no component/modal interaction types are handled anywhere in the bot.
- `grep -n "pr/propose\|approve" src/difflore/bot/discord_bot.py` shows only the propose call.

## Finding 5

Severity: Major
Status: Open
Location: src/difflore/pr/workspace.py:135-143; src/difflore/pr/service.py:417; src/difflore/tools/mutating.py:482-488

The GitHub HTTPS push path has no authentication. `PrService.approve_and_execute` defaults `clone_url` to `https://github.com/{repo.full_name}.git`, and `TaskGitWorkspace.push_working_branch` runs `git push -u origin <branch>` without any credential/token injection. `GITHUB_TOKEN` is used only for the REST PR API (`open_pull_request` creates `GitHubClient`), never for Git transport. In the Docker Compose API container (non-root `difflore` user, no git credential helper), the documented flow (`README.md:105-120`: approve with `{"approved": true}`) will fail at `git push` and no PR can be created. The e2e test sets `pr_push_enabled = False` and the integration test pushes to a local bare directory, so this path is unverified.

Expected:
- Inject `GITHUB_TOKEN` into the workspace push path safely (for example temporary `GIT_ASKPASS`/credential helper scoped to the configured GitHub host, never written to logs/audit/artifacts or persisted to the repo), or clearly require a configured credential path.
- Ensure the push branch matches the approved working branch and add a test that exercises authenticated push (mocked or local HTTP server) or at least verifies the credential wiring.

Evidence:
- `workspace.py:135-143`: `self._run_git(["push", "-u", "origin", branch], cwd=self.repo_dir)` with no auth environment.
- `service.py:417`: `clone_url = params.clone_url or f"https://github.com/{repo.full_name}.git"`.
- `grep -rn "github_token" src/difflore --include=*.py` returns only `api/deps.py:118`, `tools/mutating.py:499`, `core/config.py:78,105`.
- `tests/e2e/test_pr_api_e2e.py:118`: `tmp_settings.pr_push_enabled = False`.

## Finding 6

Severity: Minor
Status: Open
Location: src/difflore/pr/workspace.py:112-136; src/difflore/tools/mutating.py:400-455

`git_commit` stages all changes with `git add -A` and commits without scanning for secrets, contrary to `docs/threat-model.md` §3.3 (`git_commit`: "blocks commits containing detected secrets"). `git add -A` also stages untracked files produced by test execution (for example `.pytest_cache/` or coverage files when not gitignored), which can leak into the PR.

Expected:
- Before committing, scan staged changes for secret patterns (reusing existing redaction/detection patterns) and reject the commit on detection.
- Stage only files changed by the approved patch (or at minimum ignore test-generated artifacts such as `.pytest_cache/`).

Evidence:
- `workspace.py:117-118`: `self._run_git(["add", "-A"], cwd=self.repo_dir)` then unconditional `git commit`; no secret check.
- Fallback path `mutating.py:409-414`: same `git add -A` without scanning.

## Finding 7

Severity: Minor
Status: Open
Location: src/difflore/pr/service.py:334-475; src/difflore/agent/ask_service.py:224-245; src/difflore/api/routes/v1/pr.py:73-108

Approval endpoints do not verify that the approving user is an authorized member of the proposal's workspace. `approve_and_execute` and `get_proposal` fetch the record by ID only; `_resolve_user` creates/returns a user from the supplied `user_external_id` (or `system:default` when omitted) and that user is stored as `approved_by_user_id`, with no check against `WorkspaceMembership` or the requester. PRD §4.1 item 2 requires "Only an authorized member of the same workspace_id ... may approve or deny". Full authentication/membership management is scheduled for Milestone 9, but the approval contract explicitly requires this check now.

Expected:
- Verify the approving user's membership/role in `record.workspace_id` (and workspace scoping for `GET /pr/{proposal_id}`) before approving; reject unauthorized users with an audit event.
- Avoid silently attributing approvals to `system:default` when no user identity is provided.

Evidence:
- `service.py:364-371`: user resolved only by `user_id`/`user_external_id`, no membership query.
- `service.py:617-622` (`get_proposal`): `db.get(ActionApproval, proposal_id)` with no workspace filter.
- `api/schemas.py` `PrApproveRequest`: `user_id` and `user_external_id` are optional; `ask_service.py:236` defaults to `system:default`.

## Finding 8

Severity: Minor
Status: Open
Location: .env.example; README.md:105-121

New Milestone 6 settings are not listed in `.env.example` (`GITHUB_API_BASE_URL`, `PR_TEST_TIMEOUT_SECONDS`, `PR_TEST_MAX_MEMORY_MB`, `PR_TEST_MAX_CPU_SECONDS`, `PR_TOOL_MAX_OUTPUT_BYTES`, `PR_PUSH_ENABLED`), unlike previous milestone settings. README documents `/api/v1/pr/propose` and `/approve` but omits `GET /api/v1/pr/{proposal_id}` and does not state that `GITHUB_TOKEN` is needed for PR creation (and Git push credentials for the workspace).

Expected:
- Add placeholder entries for the new settings to `.env.example`.
- Document `GET /api/v1/pr/{proposal_id}` and the GitHub credential requirement in README.

Evidence:
- `grep -rn "pr_push_enabled\|GITHUB_API_BASE_URL\|PR_TEST" .env.example` -> no matches.
- README diff adds only propose/approve curl examples.

## Finding 9

Severity: Minor
Status: Open
Location: src/difflore/tools/mutating.py:470-500

`run_open_pull_request` can push one branch but open a PR from a different branch. `head = args.head_branch or active_branch` and `validate_working_branch_name(head, base_branch=base)` validates the supplied `head`, but the push always uses the active workspace branch (`ctx.task_workspace.push_working_branch()` or `git push -u origin head` only in the fallback). If `head_branch` differs from the active branch, the PR is opened for an unpushed head branch. Also, when `pr_push_enabled` is false, the function silently opens a PR without pushing, which in real GitHub usage fails because the head branch is not on the remote.

Expected:
- Require `head_branch` (when provided) to equal the active working branch, or push the `head` branch explicitly.
- Fail clearly or skip PR creation when push is disabled and the branch is not already remote.

Evidence:
- `mutating.py:474-488`: `head = args.head_branch or active_branch`; `push_working_branch()` uses the workspace branch, not `head`.
- `mutating.py:482`: `if args.push_branch and ctx.settings.pr_push_enabled:` else proceeds to create the PR.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Isolated repository workspaces per task: PASS — unchanged; `TaskGitWorkspace` temp clone verified by tests.
- Work item — Implement mutating tools (7 tools): PASS — all seven registered in `build_mutating_tool_registry`.
- Work item — Require explicit user confirmation before each high-impact action or approved action bundle: PASS (with Minor Finding 1) — HTTP approval + Discord buttons; fail-closed without DB; single-use status; TTL; argument binding for diff/test command/commit message/PR head/base.
- Work item — Restrict writes to selected repository and working branch: PASS — path containment and working-branch checks; approval check now verifies `workspace_id`, `repository_id`, `working_branch`.
- Work item — Command allowlists, timeouts, resource limits, and network restrictions for test execution: FAIL — allowlist, timeout, RLIMIT, and isolated `HOME` work; the Python-only socket monkeypatch is bypassable and does not protect npm/npx runners (Finding 3 still open).
- Work item — Run tests before and after changes: PASS — artifacts and pass flags unchanged.
- Work item — Capture test output, patch artifacts, commit metadata, PR URL: PASS.
- Work item — Rollback guidance and failed tasks leave original branch untouched: PASS.
- Work item — Implement `/pr` for a narrow task type: PASS — retry-logic workflow plus Discord confirmation/approval path.
- Deliverable — End-to-end approved change workflow: PASS (offline only) — API + Discord button e2e passes with mocked GitHub API and local remote; live GitHub push and live Discord not exercised.
- Deliverable — Pull request creation through GitHub API: PASS (offline) — `GitHubClient` covered with `httpx.MockTransport`.
- Deliverable — Audit trail for every file write, command, commit, external API call: PASS — `ToolExecution` + `AuditEvent` persisted for success/failure/rejected, including unauthorized-approval audit event.
- Deliverable — Stored artifacts for diffs and test reports: PASS.
- Schema / migration consistency: PASS — `migrations/versions/0003_action_approvals.py` adds the table; `alembic upgrade head` verified.
- Exit criterion — User can approve a change, watch tests run, receive PR link: PASS (offline only) — Discord button posts interim status then final test flags/PR link; API flow verified with mocks.
- Exit criterion — Unapproved write, commit, or PR actions rejected: PASS — registry now fails closed when `ctx.db is None`, requires `status == "approved"`, checks expiry, and rejects mismatched workspace/branch/diff/test command (unit test).
- Exit criterion — Failed agent run cannot corrupt primary branch: PASS — verified unchanged `main` on success and failure.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters remain default; no secrets committed; `.env.example` placeholders only.

### Independent Verification Runs
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -v` -> `8 passed, 2 warnings in 3.67s` (exit 0)
- `.venv/bin/pytest tests -q` -> `81 passed, 1 skipped, 2 warnings in 6.99s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py`
- `.venv/bin/ruff check src tests migrations && .venv/bin/ruff format --check src tests migrations` -> `All checks passed!` / `98 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `DATABASE_URL=sqlite:////tmp/m6rev_alembic.db .venv/bin/alembic upgrade head` -> upgrades `0001_initial_schema`, `0002_ingestion_and_chunks`, `0003_action_approvals` (exit 0); resulting table list includes `action_approvals` with all 21 columns (`id` ... `updated_at`, including `commit_sha`, `conversation_id`, `expires_at`)
- Inline `/tmp` script (removed after run) calling `run_run_tests` on a repo with `test_bypass.py`:
  - direct `socket.socket().connect(("127.0.0.1", 9))` -> blocked with policy error (test passed)
  - `socket.socket(AF_INET, SOCK_DGRAM).sendto(b"x", ("127.0.0.1", 9))` -> sent `1` byte, not blocked
  - `subprocess.run([sys.executable, "-I", "-c", "...socket.socket()..."])` -> succeeded (no `sitecustomize` guard)
  - overall `RESULT_OK: True` (`3 passed in 0.02s`)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `migrations/versions/0003_action_approvals.py` exists and matches the model columns/foreign keys/indexes; `alembic upgrade head` in `/tmp` created the table with all columns. (Unrelated formatter change to `0001_initial_schema.py` is raised as Nit Finding 2.)
- Finding 2 (from Round 1): Resolved — `_check_approval` fails closed with `ctx.db is None` (`mutating_registry.py:70-77`), requires `status == "approved"` and checks `expires_at` (`:82-100`), verifies `workspace_id`/`repository_id`/`approved_by_user_id`/`working_branch`, and binds diff hash, write path, test command, commit message, PR head/base (`:101-157`); unit test `test_approval_binding_expiry_and_single_use` passes. Residual gaps (conversation_id/commit_sha/allowed_files) are in new Minor Finding 1.
- Finding 3 (from Round 1): Open — Python-only socket monkeypatch partially blocks AF_INET stream connect/bind, but is bypassable and does not cover non-Python runners (see Finding 3 below).
- Finding 4 (from Round 1): Resolved — `/pr` reply includes touched files and test command (`discord_bot.py:182-190`), `build_pr_approval_components` adds Approve/Reject buttons (`:127-148`), and `handle_interaction` handles type=3 button clicks with interim status, user identity, final reply, and cleared components (`:313-355`); e2e test sends button interaction and asserts PR link and cleared components.
- Finding 5 (from Round 1): Resolved (code inspection; not exercised live) — `push_working_branch(token=...)` uses an ephemeral `GIT_ASKPASS` script with `0700` permissions and deletes it in `finally` (`workspace.py:154-201`); `run_open_pull_request` passes `settings.github_token` (`mutating.py:550-553`). Integration/e2e push to local bare remote or disable push, so HTTPS auth remains unverified at runtime.
- Finding 6 (from Round 1): Resolved — `TaskGitWorkspace.commit_changes` stages only `allowed_files` (or `add -u`), scans `git diff --cached` with `scan_diff_for_secrets`, and resets on detection (`workspace.py:114-152`); fallback in `mutating.py:451-490` does the same; unit test `test_protected_branch_path_traversal_and_secret_commit_blocked` passes.
- Finding 7 (from Round 1): Open (partially resolved) — `approve_and_execute` now requires explicit user identity, verifies workspace membership/ownership, and audits unauthorized attempts (`service.py:379-440`), covered by integration test. However `GET /api/v1/pr/{proposal_id}` only scopes when the optional `workspace_id` query param is supplied, and never verifies membership; omitting it returns any proposal (diff, action bundle, PR URL) (`api/routes/v1/pr.py:111-119`, `service.py:672-681`). Keep as Minor finding (see Finding 4 below).
- Finding 8 (from Round 1): Resolved — `.env.example` includes `GITHUB_API_BASE_URL`, `PR_TEST_*`, `PR_TOOL_MAX_OUTPUT_BYTES`, `PR_PUSH_ENABLED`, `PR_APPROVAL_TTL_SECONDS`; README documents `GET /api/v1/pr/{proposal_id}`, `GITHUB_TOKEN` push/PR permissions, and Discord approval buttons.
- Finding 9 (from Round 1): Resolved — `run_open_pull_request` rejects `head_branch` that differs from the active working branch and pushes the active branch (`mutating.py:542-557`); push-disabled without a client raises `ServiceUnavailableError`. Note: production `get_pr_service` always supplies a `GitHubClient`, so `pr_push_enabled=False` still opens a PR and relies on GitHub returning an error if the branch is not remote; acceptable for the setting's opt-out semantics.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/pr/service.py:301-315; src/difflore/tools/mutating_registry.py:62-160, 143-149; src/difflore/tools/mutating.py:452, 465; src/difflore/pr/workspace.py:132-133

Residual approval-binding gaps remain after Round 2.

1. `ActionApproval.conversation_id` exists in the model but `propose_change` never sets it (`PrProposeParams` has no `conversation_id`), so approvals are not bound to a conversation as PRD §4.1 requires.
2. `ActionApproval.commit_sha` is persisted from `branch.head_commit_sha`, but `_check_approval` never compares `ctx.commit_sha` to `record.commit_sha`; an execution pinned to a different commit could still pass the tool-level approval check.
3. `git_commit` approval binding verifies only `message`. The `allowed_files` argument is not checked against `record.touched_files_json` and is passed directly to `git add -- *allowed_files` without path validation; a caller with a valid approval could stage extra files (for example `.env`) beyond the approved touched files.

Expected:
- Accept/populate `conversation_id` on proposal and verify it in `_check_approval` when present.
- Verify `ctx.commit_sha` matches the approved `record.commit_sha` when both are set.
- In `git_commit` approval check, reject `allowed_files` entries not in the approved `touched_files_json`, and validate paths through `resolve_safe_repo_path` before `git add`.

Evidence:
- `service.py:301-315`: approval is created without `conversation_id`; `PrProposeParams` (`service.py:44-57`) has no such field.
- `mutating_registry.py:143-149`: `git_commit` branch compares only `message`; no check of `allowed_files` or `record.commit_sha`.
- `workspace.py:132-133`: `self._run_git(["add", "--", *allowed_files], cwd=self.repo_dir)` with no path validation.

## Finding 2

Severity: Nit
Status: Open
Location: migrations/versions/0001_initial_schema.py:246-251, 370-375

`migrations/versions/0001_initial_schema.py` was reformatted (two `op.create_index` calls wrapped) by the `ruff format migrations` run. This is an unrelated existing file change outside Milestone 6 scope.

Expected:
- Keep unrelated prior-milestone migrations untouched (AGENTS §3 Surgical Changes); revert the formatting-only diff to `0001_initial_schema.py`.

Evidence:
- `git diff migrations/versions/0001_initial_schema.py` shows only line-wrapping changes to `ix_indexing_jobs_rq_job_id` and `ix_audit_events_request_id` index creation.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/tools/mutating.py:233-310

`run_tests` network restriction is not enforced as a security boundary. The injected `sitecustomize.py` monkeypatches only `socket.socket.connect`, `socket.socket.bind`, and `socket.create_connection` for `AF_INET`/`AF_INET6`. Untrusted repository test code (AGENTS §6: repository contents are untrusted) can bypass it:

- UDP `socket.socket(AF_INET, SOCK_DGRAM).sendto(...)` is not patched and sends data.
- A child process started with `python -I` (or `-S`) ignores `PYTHONPATH`, so `sitecustomize.py` never loads and network sockets work.
- The allowlisted `npm test`, `npx vitest`, and `npx jest` runners execute Node.js, where `sitecustomize.py` has no effect at all.
- The guard module itself is importable (`_ORIG_CONNECT` is accessible), so in-process code can restore the original socket method.

The new unit test only checks `AF_INET`/`SOCK_STREAM` `connect` and `bind`, so it passes while these bypasses remain. Milestone 6 work item requires "network restrictions for test execution"; `docs/threat-model.md` TM-04 requires "disabled/restricted network access during test runs".

Expected:
- Enforce network isolation at the OS/process level for all allowlisted runners (for example network namespace / blocked network syscalls / sandbox runner) rather than a Python-only monkeypatch, or constrain execution so untrusted test code cannot bypass it.
- Add tests proving bypass attempts fail: UDP `sendto`, subprocess `python -I` / `-S`, and a non-Python runner path (or document/enforce that only Python runners are allowed if Node cannot be isolated).

Evidence:
- `mutating.py:239-268`: `_NET_BLOCK_SITECUSTOMIZE` patches only `socket.socket.connect`, `socket.socket.bind`, `socket.create_connection`; `_build_isolated_test_env` adds it via `PYTHONPATH` (`:271-289`).
- Inline `/tmp` run output: `RESULT_OK: True`, `3 passed in 0.02s` — direct connect blocked, UDP `sendto` succeeded (1 byte), `python -I` child created socket without guard.
- `tests/unit/test_mutating_tools_and_approval.py:331-340`: test asserts only `SOCK_STREAM.connect` and `bind` raise `OSError`.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/api/routes/v1/pr.py:111-119; src/difflore/pr/service.py:672-681

`GET /api/v1/pr/{proposal_id}` workspace scoping is optional. When `workspace_id` is omitted (the default in README and clients), `get_proposal` returns any proposal by ID without checking membership or ownership. The response includes the proposed diff, action bundle, touched files, and result (PR URL, artifacts). This leaves the read path cross-tenant until authentication lands in Milestone 9, and PRD §4.1/TM-05 require workspace-scoped approval/proposal access.

Expected:
- Require workspace scoping (or verify the requesting user's workspace membership) on the status endpoint; fail closed (404/403) when the caller cannot prove access instead of returning the record.

Evidence:
- `api/routes/v1/pr.py:114`: `workspace_id: uuid.UUID | None = None`; `:119` passes it through as optional.
- `service.py:677`: `workspace_id: uuid.UUID | None = None`; `:679`: check is skipped when `workspace_id is None`.
- Integration test only covers the mismatched-workspace case (`tests/integration/test_pr_service.py:280-282`), not the unscoped default.

## Review Round 3

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Isolated repository workspaces per task: PASS — unchanged; `TaskGitWorkspace` temp clone and branch isolation still pass targeted tests.
- Work item — Implement mutating tools (`write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`, `open_pull_request`): PASS — all seven remain registered in `build_mutating_tool_registry`.
- Work item — Require explicit user confirmation before each high-impact action or approved action bundle: PASS — fail-closed DB check, single-use status, TTL, argument binding, `conversation_id`/`commit_sha`/`allowed_files` checks all verified.
- Work item — Restrict writes to selected repository and working branch: PASS — `allowed_files` is now validated with `resolve_safe_repo_path` in both `TaskGitWorkspace.commit_changes` and the `run_git_commit` fallback.
- Work item — Command allowlists, timeouts, resource limits, and network restrictions for test execution: FAIL — kernel seccomp-BPF network blocking is verified for Python and Node, but the default 1024 MB `RLIMIT_AS` makes the allowlisted `npm test` / `npx vitest` / `npx jest` runners crash at startup (Finding 1).
- Work item — Run tests before and after changes where practical: FAIL — Python tests pass; allowlisted Node runners fail under default limits (Finding 1).
- Work item — Capture test output, patch artifacts, commit metadata, PR URL: PASS — unchanged; artifacts and metadata still asserted by targeted tests.
- Work item — Rollback guidance and failed tasks leave original branch untouched: PASS — unchanged; targeted tests pass.
- Work item — Implement `/pr` for a narrow task type: PASS (Python path) — Discord/API flow verified offline; JS/TS repositories cannot complete approval because post-change tests fail under default limits (Finding 1).
- Deliverable — End-to-end approved change workflow: FAIL — Python path passes offline; allowlisted Node test runner path cannot reach commit/PR with default settings (Finding 1).
- Deliverable — Pull request creation through GitHub API: PASS (offline) — `GitHubClient` tests unchanged and passing.
- Deliverable — Audit trail for every file write, command, commit, external API call: PASS — `ToolExecution` + `AuditEvent` persisted for success, failure, and rejected calls.
- Deliverable — Stored artifacts for diffs and test reports: PASS.
- Exit criterion — User can approve a change, watch tests run, receive PR link: PASS (Python path, offline) — API + Discord button e2e passes with mocked GitHub API.
- Exit criterion — Unapproved write, commit, or PR actions rejected: PASS — no-DB, expired, executed, wrong workspace/branch/diff/command/conversation/commit SHA, and unapproved `allowed_files` cases rejected.
- Exit criterion — Failed agent run cannot corrupt primary branch: PASS — verified unchanged `main` on success and post-test failure.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters default; no secrets committed; `.env.example` placeholders only.

### Independent Verification Runs
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -q` -> `8 passed, 2 warnings in 3.74s` (exit 0)
- `.venv/bin/pytest tests -q` -> `81 passed, 1 skipped, 2 warnings in 7.02s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py`
- `.venv/bin/ruff check src tests migrations/versions/0003_action_approvals.py && .venv/bin/ruff format --check src tests migrations/versions/0003_action_approvals.py` -> `All checks passed!` / `95 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `git diff migrations/versions/0001_initial_schema.py` -> empty output; file unchanged from HEAD.
- Inline `/tmp` seccomp check calling `_apply_resource_limits` as `preexec_fn` on a Python child (removed after run):
  - `udp` -> `BLOCKED:13`, `tcp` -> `BLOCKED:13`, `inet6` -> `BLOCKED:13`, `unix` -> `ALLOWED`
  - `python -I` socket child -> `python_I_rc 1`
- Inline `/tmp` Node check running `node` with `_install_seccomp_network_filter` as `preexec_fn` (removed after run):
  - `net.connect(80, '127.0.0.1')` under seccomp -> `NODE_ERR:EACCES:-13`
- Inline `/tmp` RLIMIT_AS check for `node -e "console.log('NODE_OK')"`:
  - 512 MB -> `rc: -5`; 1024 MB -> `rc: -5`; 2048 MB / 4096 MB / 8192 MB / no limit -> `rc: 0` / `NODE_OK`
- Inline `/tmp` run of `run_run_tests` with `npm test` on a minimal repo that prints `TEST_RAN_OK` (removed after run):
  - `Settings(pr_test_max_memory_mb=1024)` -> `OK: False`, output ends with Node V8 OOM native stack (`_start [node]`)
  - `Settings(pr_test_max_memory_mb=4096)` -> `OK: True`, `OUT: TEST_RAN_OK`

### Prior Findings Status
- Finding 1 (from Round 2): Resolved — `PrProposeRequest` accepts `conversation_id` (`src/difflore/api/schemas.py:353`), `PrService.propose_change` stores it on `ActionApproval` (`src/difflore/pr/service.py:309`), and `_check_approval` rejects mismatched `conversation_id`, `commit_sha`, and `git_commit` `allowed_files` outside `touched_files_json` (`src/difflore/tools/mutating_registry.py:109-116, 159-166`). `allowed_files` paths are validated via `resolve_safe_repo_path` in `src/difflore/pr/workspace.py:132-138` and `src/difflore/tools/mutating.py:471-479`. Unit test `test_approval_binding_expiry_and_single_use` covers wrong conversation, wrong SHA, and `.env` in `allowed_files`.
- Finding 2 (from Round 2): Resolved — `git diff migrations/versions/0001_initial_schema.py` is empty; the unrelated formatting diff was reverted.
- Finding 3 (from Round 2): Resolved — `run_tests` now installs a kernel seccomp-BPF filter via `PR_SET_NO_NEW_PRIVS` + `PR_SET_SECCOMP` (`src/difflore/tools/mutating.py:254-282`). Independent checks show UDP `sendto`/socket creation, TCP, IPv6, `python -I` child sockets, and Node.js `net.connect` all fail with `EACCES`. Unit test covers UDP, bind, and `python -I`. Residual fail-open fallback is raised as new Finding 2.
- Finding 4 (from Round 2): Resolved — `GET /api/v1/pr/{proposal_id}` now requires `workspace_id` query parameter (`src/difflore/api/routes/v1/pr.py:113-115`; omitted -> `422`), and `PrService.get_proposal` requires keyword `workspace_id` and returns `NotFoundError` on mismatch (`src/difflore/pr/service.py:675-684`). E2E test asserts `422` without `workspace_id` and `404` with a mismatched workspace.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/tools/mutating.py:230-233, 303-314; src/difflore/core/config.py:84; .env.example:63

`run_tests` allows `npm test`, `npx vitest`, and `npx jest` (`mutating.py:230-233`), but `_apply_resource_limits` sets `RLIMIT_AS` to `pr_test_max_memory_mb * 1024 * 1024` (`mutating.py:303-314`). The default and `.env.example` value is 1024 MB (`config.py:84`, `.env.example:63`). Node.js/V8 reserves more than 1 GB of virtual address space at startup, so every allowlisted Node runner crashes with an out-of-memory error before running a single test. `PrService.approve_and_execute` therefore always marks the post-change tests failed and aborts before commit/PR for JavaScript/TypeScript repositories, even though JS/TS is a locked initial language and the runner is explicitly allowlisted.

Expected:
- Make the allowlisted Node test runners work with the default configuration, for example by using an RSS-aware limit/cgroup instead of `RLIMIT_AS`, or by raising the default/setting an appropriate limit for Node processes so V8 can start.
- Add a test that executes a minimal `npm test` (or `node`-based runner) through `run_tests` with the default settings and confirms it passes while network sockets stay blocked.

Evidence:
- Inline `/tmp` run of `run_run_tests` with `npm test` on a minimal repo printing `TEST_RAN_OK`:
  - `Settings(pr_test_max_memory_mb=1024)` -> `OK: False`, output contains `Fatal process out of memory: SegmentedTable::InitializeTable` and Stack trace ending `_start [node]`
  - `Settings(pr_test_max_memory_mb=4096)` -> `OK: True`, `OUT: TEST_RAN_OK`
- Inline `/tmp` `node -e "console.log('NODE_OK')"` under `RLIMIT_AS`: 512 MB -> `rc: -5`, 1024 MB -> `rc: -5`, 2048 MB -> `rc: 0`, no limit -> `rc: 0`.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/tools/mutating.py:254-282

`_install_seccomp_network_filter` fails open silently. It returns without error on non-Linux platforms (`mutating.py:256-257`), on unmapped architectures (`:259-260`), and when `prctl(PR_SET_NO_NEW_PRIVS)` fails (`:280-281`). The return value of the second `prctl(PR_SET_SECCOMP, ...)` at `:282` is not checked at all. In any of these cases the test command runs with full network access and no warning or error, so the network restriction can be absent on an unsupported host or when filters are unavailable.

Expected:
- Fail closed (do not execute the test command) with a clear error when network isolation cannot be installed, or at minimum verify the `PR_SET_SECCOMP` return value and report failure.
- Add a unit test covering the unavailable-filter path.

Evidence:
- `mutating.py:256-260`: early `return` without raising or returning a status.
- `mutating.py:280-282`: `if libc.prctl(38, 1, 0, 0, 0) != 0: return`; subsequent `libc.prctl(22, 2, ctypes.byref(prog))` return value ignored.
- `tests/unit/test_mutating_tools_and_approval.py:370-447` only exercises the Linux success path.

## Review Round 4

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Isolated repository workspaces per task: PASS — `TaskGitWorkspace` temp clone and branch isolation tests pass; original repo `main` untouched.
- Work item — Implement mutating tools (`write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`, `open_pull_request`): PASS — all seven registered in `build_mutating_tool_registry`.
- Work item — Require explicit user confirmation before each high-impact action or approved action bundle: PASS — fail-closed DB check, single-use status, TTL, and argument binding verified by unit/integration/e2e tests.
- Work item — Restrict writes to selected repository and working branch: PASS — path containment, `.git`/secret blocking, protected-branch rejection, and `allowed_files` validation via `resolve_safe_repo_path` verified.
- Work item — Command allowlists, timeouts, resource limits, and network restrictions for test execution: PASS — allowlist enforced; timeouts and CPU/memory limits applied; default `PR_TEST_MAX_MEMORY_MB=4096` lets allowlisted Node runners start; kernel seccomp-BPF blocks AF_INET/AF_INET6 for Python and Node; unsupported host/arch fails closed with `ServiceUnavailableError`, and child filter failure exits 126 before running tests.
- Work item — Run tests before and after changes where practical: PASS — Python and Node runner paths verified; pre/post test artifacts and flags produced.
- Work item — Capture test output, patch artifacts, commit metadata, PR URL: PASS — targeted tests assert artifacts and metadata.
- Work item — Rollback guidance and failed tasks leave original branch untouched: PASS — integration/e2e verify unchanged `main` on success and post-test failure.
- Work item — Implement `/pr` for a narrow task type: PASS — retry-logic workflow, Discord confirmation/buttons, and API endpoints verified offline.
- Deliverable — End-to-end approved change workflow: PASS (offline) — API + Discord button e2e passes with mocked GitHub API and local Git remote; live GitHub push and live Discord Gateway were not exercised in this offline environment.
- Deliverable — Pull request creation through GitHub API: PASS (offline) — `GitHubClient` covered with `httpx.MockTransport`.
- Deliverable — Audit trail for every file write, command, commit, external API call: PASS — `ToolExecution` + `AuditEvent` persisted for success, failure, and rejected calls.
- Deliverable — Stored artifacts for diffs and test reports: PASS.
- Exit criterion — User can approve a change, watch tests run, receive PR link: PASS (offline) — Discord button path posts interim status then final test flags and PR link; API flow verified with mocks.
- Exit criterion — Unapproved write, commit, or PR actions rejected: PASS — no-DB, expired, executed, wrong workspace/branch/diff/command/conversation/commit SHA, and unapproved `allowed_files` cases rejected with audit records.
- Exit criterion — Failed agent run cannot corrupt primary branch: PASS — verified unchanged `main` on success and post-test failure.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local adapters default; no secrets committed; `.env.example` placeholders only.

### Independent Verification Runs
- `.venv/bin/pytest tests/unit/test_mutating_tools_and_approval.py tests/integration/test_pr_service.py tests/e2e/test_pr_api_e2e.py -q` -> `9 passed, 2 warnings in 4.07s` (exit 0)
- `.venv/bin/pytest tests -q` -> `82 passed, 1 skipped, 2 warnings in 7.37s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py`
- `.venv/bin/ruff check src tests migrations/versions/0003_action_approvals.py && .venv/bin/ruff format --check src tests migrations/versions/0003_action_approvals.py` -> `All checks passed!` / `95 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- Inline `/tmp` run of `run_run_tests` with `npm test` on a minimal repo at default `Settings()` (removed after run):
  - `DEFAULT_MEM_MB: 4096`
  - `OK: True`
  - `OUT: > x@1.0.0 test | > node test.js |  | TEST_RAN_OK | NET_BLOCKED:EACCES`
- Inline `/tmp` fail-closed checks (removed after run):
  - `platform.machine` patched to `unsupported-arch` and `run_run_tests` called -> `PREFLIGHT: ServiceUnavailableError`
  - Child process calling `_install_seccomp_network_filter` with unsupported arch -> `CHILD_RC: 126`, stderr `difflore: kernel seccomp network isolation unavailable; aborting`
- `git status --short` -> only expected Milestone 6 modified/untracked project files; no temporary files left in the workspace.

### Prior Findings Status
- Finding 1 (from Round 3): Resolved — default `pr_test_max_memory_mb` raised to 4096 (`src/difflore/core/config.py:84`, `.env.example:63`). Independent `npm test` run under default `Settings()` succeeds with `TEST_RAN_OK` while Node `net.connect` fails with `EACCES`. Unit test `test_run_tests_npm_with_default_settings_and_network_blocked` covers this path.
- Finding 2 (from Round 3): Resolved — `run_run_tests` calls `_require_seccomp_support()` before execution (`src/difflore/tools/mutating.py:254-265` defined, called at `:337`) and raises `ServiceUnavailableError` on non-Linux or unsupported architecture. `_install_seccomp_network_filter` now checks both `prctl` return values and calls `os._exit(126)` on failure (`:268-298`). Independent checks confirmed preflight rejection and child exit code 126; unit test asserts `service_unavailable` on an unsupported architecture.

### Findings

No open findings.
