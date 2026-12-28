## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work item — Production Docker images and Compose profiles: FAIL — profiles and resource limits exist, but `docker-compose.prod.yml` does not remove base published ports (see Finding 3).
- Work item — Reverse proxy/TLS termination and secure secret injection: FAIL — Caddy config exists, but Docker secret injection is silently overridden by `.env` placeholder and `/metrics` is not restricted (Findings 4, 9).
- Work item — Authentication and workspace membership management: FAIL — token issuance is unauthenticated and identity-claimable; membership checks are missing on many endpoints (Findings 1, 2).
- Work item — Per-user and per-workspace rate limits: PASS — fixed-window Redis limiting per IP/user/workspace exists (note Finding 10).
- Work item — Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task: FAIL — `/fix`, `/docs`, `/pr` record zero tokens (Finding 7).
- Work item — Metrics, traces, structured audit events, and alertable health checks: FAIL — `/metrics` is in-process only so worker job metrics are invisible on the API endpoint; `/metrics` is public (Findings 8, 9).
- Work item — Retry policies and dead-letter handling for background jobs: FAIL — backoff timestamp is written but never scheduled; retries only happen manually (Finding 5).
- Work item — Data retention, deletion, export, and repository disconnect flows: FAIL — retention endpoint has no authorization/role check; `retention_days_audit_events` is unused; disconnect audit drops repository id (Findings 2, 11, 12).
- Work item — Backup/restore procedures for PostgreSQL and Qdrant: FAIL — checksum verification fails with default relative backup dir; scripts have no test coverage (Finding 6).
- Work item — Security tests for prompt injection, path traversal, secret leakage, command injection, and cross-tenant access: FAIL — tests exist but cross-tenant coverage omits most endpoints and prompt injection test only re-checks the read-only registry (Findings 2, 13).
- Work item — Document resource requirements and Docker Compose operations: PASS — `docs/operations-runbook.md` documents requirements and commands.
- Deliverable — Production-oriented Docker Compose configuration: FAIL — syntax valid, but published DB/Redis/Qdrant/API ports remain (Finding 3).
- Deliverable — Operations runbook: PASS — `docs/operations-runbook.md` present and substantive.
- Deliverable — Security review report: FAIL — `docs/security-review.md` present but makes claims contradicted by merged Compose config and endpoint behavior (Findings 2, 3).
- Deliverable — Cost and usage report: PASS (with defect) — `docs/cost-usage-report.md` present, but token/cost claims are inaccurate for `/fix`, `/docs`, `/pr` (Finding 7).
- Deliverable — Disaster recovery procedure: FAIL — `docs/disaster-recovery.md` present, but documented restore checksum step is broken (Finding 6).
- Exit Criterion — Clean environment can deploy and operate Difflore using Docker: FAIL — Compose config validates, but production override still publishes internal ports and live `docker compose up`/build was not run or verified.
- Exit Criterion — Security, observability, backup, and recovery procedures are documented and tested: FAIL — critical auth/tenant gaps; backup/restore not tested and script verification fails.
- Exit Criterion — System can explain who did what, against which repository and commit, and at what cost: FAIL — cross-tenant/audit attribution gaps and zero-token cost records for several tasks.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `.venv/bin/pytest -q` -> `121 passed, 1 skipped, 3 warnings in 13.03s` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config | grep published` -> shows `api 8000`, `postgres 5432`, `proxy 80/443`, `qdrant 6333/6334`, `redis 6379` (internal services still published)
- Temp-dir checksum experiment (copy of backup logic, outside project tree) -> `sha256sum -c SHA256SUMS` from inside backup dir returned `FAILED open or read` / exit 1
- Temp-script `Settings` check with `.env` containing `AUTH_SECRET_KEY=replace-with-32-byte-random-secret` plus `/secrets/auth_secret_key` -> resolved key was the placeholder, not the secret file
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> both syntax OK; scripts have executable mode
- Live `docker compose build/up` and live PostgreSQL/Qdrant backup/restore were not run in this environment.

### Prior Findings Status
None — initial review round.

### Findings

## Finding 1

Severity: Critical
Status: Open
Location: src/difflore/api/routes/v1/workspaces.py:82-124

`POST /api/v1/auth/tokens` is unauthenticated and issues a signed bearer token for any supplied `external_id`. It first looks up an existing user by `external_id` (or creates one) and returns a valid HMAC token with no credential, admin secret, or identity proof. With `AUTH_ENABLED=true` (production default in `docker-compose.prod.yml`), any caller can impersonate an existing user (including `system:default` or a workspace owner) by posting that user's `external_id`. This makes the entire authentication and workspace RBAC model bypassable.

Expected:
- Token issuance must require a trusted credential (admin secret, trusted bot/service authentication, or verified identity) and must not mint tokens for arbitrary existing identities without proof.

Evidence:
- `workspaces.py:82-124` `issue_access_token` has no `Depends` auth dependency and no secret check.
- `tests/unit/test_security_hardening.py:138-144` and `tests/unit/test_m09_hardening.py:245` obtain Alice/Bob tokens by calling this endpoint unauthenticated, confirming the bypass is exercised as normal behavior.

## Finding 2

Severity: Critical
Status: Open
Location: src/difflore/api/routes/v1/jobs.py:25-166; src/difflore/api/routes/v1/repositories.py:104-233; src/difflore/api/routes/v1/governance.py:79-330

Cross-tenant isolation is incomplete:
- All `/api/v1/jobs` endpoints (`list_jobs`, `list_dlq_jobs`, `replay_dlq_job`, `get_job`, `retry_job`, `cancel_job`, `get_job_events`) have no principal or workspace membership check, so any caller (any authenticated user in production) can read, cancel, retry, or replay another tenant's jobs.
- `POST /repositories/{id}/index`, `GET /repositories/{id}/indexing-status`, and `GET /repositories/{id}/chunks` have no principal/membership check, exposing and mutating other tenants' repositories.
- `GET /usage/summary`, `GET /usage/records`, and `GET /audit/events` only check membership when `workspace_id` is supplied; when omitted they return records across all workspaces.
- `POST /governance/retention/run` has no role/admin check and can purge data across all workspaces.

Expected:
- Every tenant-scoped endpoint must require workspace membership with the appropriate minimum role, and list endpoints with omitted `workspace_id` must scope results to workspaces the caller belongs to.
- Security tests must cover these cross-tenant paths.

Evidence:
- `jobs.py` contains no `principal`, `require_workspace_role`, or `get_optional_principal` usage (grep found none).
- `repositories.py:104`, `:141`, `:180` lack principal checks; only `register_repository` and `disconnect_repository` check roles.
- `governance.py:152-157`, `:173-178` filter only when `workspace_id is not None`; `:264-275` `run_data_retention` has no role guard.
- `tests/unit/test_security_hardening.py:157-171` tests only five paths; missing jobs, repository index/status/chunks, unscoped usage/audit, and retention.

## Finding 3

Severity: Major
Status: Open
Location: docker-compose.prod.yml:9,23,38,52; docs/security-review.md:7

`ports: []` in the production override does not remove the base `ports` mappings for `postgres`, `redis`, `qdrant`, and `api`. The merged Compose configuration still publishes 5432, 6379, 6333/6334, and 8000, so the production deployment exposes database, cache, vector store, and API directly, bypassing the TLS proxy. This directly contradicts the security review claim that those ports are not published.

Expected:
- Production merged config should publish only the proxy ports (80/443); internal services and API should use `expose` only (for example, remove base ports via `!reset []`/`!override` or a separate production base file).

Evidence:
- Merged `docker compose ... config` output shows `published: "5432"` (postgres), `"6379"` (redis), `"6333"`/`"6334"` (qdrant), and `"8000"` (api).
- `docs/security-review.md:7`: "Database, Redis, and Qdrant ports are not published in `docker-compose.prod.yml`."

## Finding 4

Severity: Major
Status: Open
Location: src/difflore/core/config.py:119,151-170; .env.example:82-83; docs/operations-runbook.md:29-38

Secure secret injection is broken when `.env` contains a value for `AUTH_SECRET_KEY` (including the placeholder copied from `.env.example`, which the runbook instructs the operator to copy). `_load_file_secrets` only reads `/run/secrets/<field>` or `<ENV>_FILE` when the current value is `None` or the hardcoded dev default, so the `.env` placeholder wins over Docker secrets. In addition, the app has no startup guard refusing the dev default or placeholder key when `AUTH_ENABLED=true`, so production can silently sign tokens with a publicly known value.

Expected:
- Docker secret/`*_FILE` injection should take precedence over `.env` placeholders, and production startup with `AUTH_ENABLED=true` should fail fast when `auth_secret_key` is unset, default, or the documented placeholder.

Evidence:
- Temp experiment with `.env` containing `AUTH_SECRET_KEY=replace-with-32-byte-random-secret` and `/secrets/auth_secret_key` present produced `auth_secret_value= replace-with-32-byte-random-secret`.
- `config.py:168` skips file lookup when `current is not None and not is_default_auth`.
- `docs/operations-runbook.md:29-30` starts with `cp .env.example .env` and says secrets can come from `/run/secrets/*`.

## Finding 5

Severity: Major
Status: Open
Location: src/difflore/worker/tasks.py:146-152; src/difflore/worker/main.py:23; src/difflore/worker/queue.py:102-125

The retry policy does not actually retry. `execute_job` computes an exponential backoff and sets `next_retry_at`, then sets status `failed` and re-raises, but no scheduler, cron, or worker code consumes `next_retry_at` to re-enqueue the job (`worker.work(with_scheduler=False)` and no `enqueue_at`/scheduler job). Failed jobs stay `failed` until a manual `/api/v1/jobs/{id}/retry`, so automatic backoff retries are dead data and dead-lettering is only reached after manual retries.

Expected:
- Failed jobs should be automatically re-enqueued at `next_retry_at` until `max_retries` is reached, then moved to the dead-letter queue (or the manual-only behavior must be documented as the policy; the current implementation claims automatic exponential backoff).

Evidence:
- `grep` for `next_retry_at` shows only writes in `tasks.py`/`queue.py`, no reads/scheduling.
- `worker/main.py:23` runs `worker.work(with_scheduler=False)`; no `enqueue_at` usage exists.
- `tests/unit/test_m09_hardening.py:154-210` drives two attempts manually, so it does not verify automatic retry.

## Finding 6

Severity: Major
Status: Open
Location: scripts/backup.sh:29; scripts/restore.sh:20; docs/disaster-recovery.md:10-26

Backup/restore checksum verification fails with the default relative backup path. `backup.sh` writes `SHA256SUMS` entries with paths prefixed by `${TARGET_DIR}` (for example `./backups/<ts>/postgres.dump`), while `restore.sh` verifies after `cd "${BACKUP_DIR}"`, so the recorded relative paths no longer resolve. Additionally, no test or verification covers these scripts despite the exit criterion "backup, and recovery procedures are documented and tested."

Expected:
- Checksums should be recorded and verified with consistent paths (for example basenames or verification from the same working directory), and backup/restore should have at least a verification test or documented dry-run check.

Evidence:
- Temp experiment reproduced: `SHA256SUMS` line `...  ./backups/TS/postgres.dump`; after `cd ./backups/TS && sha256sum -c SHA256SUMS` output `FAILED open or read`, exit 1.
- `bash -n` passes for both scripts, but no test references `backup.sh` or `restore.sh` (grep found none in `tests/`).

## Finding 7

Severity: Major
Status: Open
Location: src/difflore/api/routes/v1/fix.py:51-63; src/difflore/api/routes/v1/docs.py:73-85; src/difflore/api/routes/v1/pr.py:59-68; docs/cost-usage-report.md:5

Usage recording for `/fix`, `/docs`, and `/pr` calls `record_usage` without `prompt_tokens`, `completion_tokens`, or `tool_calls_count`, so those fields are always 0. For hosted providers these tasks therefore always record estimated cost `$0.00` and zero token usage. Only `/ask` records token counts (`tokens_used`). This fails the work item "Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task" and contradicts the cost report claim that every `/ask`, `/fix`, `/pr`, `/docs` task records tokens.

Expected:
- Each task should record actual or estimated prompt/completion token counts and tool-call counts so token usage and cost estimation work for hosted providers.

Evidence:
- `fix.py:51-63`, `docs.py:73-85`, `pr.py:59-68` omit token fields and `tool_calls_count`.
- `docs/cost-usage-report.md:5` says every `/ask`, `/fix`, `/pr`, `/docs`, and indexing task records `prompt_tokens`, `completion_tokens`, `total_tokens`, `tool_calls_count`.

## Finding 8

Severity: Major
Status: Open
Location: src/difflore/core/observability.py:35-133; src/difflore/api/routes/health.py:108-114; src/difflore/worker/tasks.py:108-140; docs/operations-runbook.md:42

Prometheus metrics are stored only in an in-process registry. The worker runs as a separate container/process and records `difflore_jobs_total`, `difflore_jobs_dlq_total`, and indexing token/latency counters into its own memory, but the API `/metrics` endpoint only exposes the API process's registry. Background-job metrics documented in the runbook can never appear on `/metrics` in the Docker deployment.

Expected:
- Metrics emitted by the worker should be exposed/scrapable (for example a worker metrics endpoint, push gateway, or shared store), or documentation must not claim those metrics appear on the API `/metrics` endpoint.

Evidence:
- `observability.py` defines a module-global `MetricsRegistry` with in-memory dicts; no external/multi-process aggregation.
- `worker/tasks.py` calls `metrics_registry.inc_counter("difflore_jobs_total", ...)`; `health.py:108` serves only the API process registry.
- `docs/operations-runbook.md:42` lists `difflore_jobs_total`, `difflore_jobs_dlq_total` under `GET /metrics`.

## Finding 9

Severity: Minor
Status: Open
Location: docker/Caddyfile:16-22; src/difflore/api/routes/health.py:108-114

`GET /metrics` has no authentication, and `docker/Caddyfile` forwards it publicly through the proxy while only carrying a comment saying "Restrict /metrics to internal or authenticated scrapers in production" with no actual restriction. Business metrics (request paths, usage counters) are exposed to any internet caller.

Expected:
- `/metrics` should be restricted in production (for example Caddy `respond 403` for non-internal sources or an authenticated route) or explicitly documented as public with justification.

Evidence:
- `Caddyfile:21-23` comment followed by unconditional `reverse_proxy api:8000`.
- `health.py:108` has no `Depends` auth.

## Finding 10

Severity: Minor
Status: Open
Location: src/difflore/api/middleware.py:135-157

The per-workspace rate limit trusts the client-supplied `X-Workspace-ID` header, path, or query parameter without verifying membership. Callers can omit or vary the header to bypass the workspace limit (the per-user limit still applies for valid tokens, but unauthenticated callers get only IP scope). The subject key is also attacker-chosen, so one caller can consume another workspace's quota.

Expected:
- Scope workspace rate limits to workspaces verified from the authenticated principal/membership or resource lookup, not arbitrary client input.

Evidence:
- `middleware.py:144-147` reads `request.headers.get("X-Workspace-ID")` directly and uses it as the rate-limit subject key without validation.

## Finding 11

Severity: Minor
Status: Open
Location: src/difflore/api/routes/v1/repositories.py:238-267

`disconnect_repository` performs best-effort Qdrant cleanup inside `try/except Exception: pass`, then deletes the database repository and commits even if vector deletion failed, leaving orphaned vectors with no warning or failure. The audit event also records `repository_id=None`, so the disconnect audit entry loses the repository UUID (only the display name remains in `target_summary`).

Expected:
- Vector cleanup failure should be surfaced or recorded (for example partial failure audit/metric), and the disconnect audit event should include `repository_id`.

Evidence:
- `repositories.py:252-256` swallows all exceptions before `db.delete(repo)`/`db.commit()`.
- `repositories.py:266` passes `repository_id=None`.

## Finding 12

Severity: Minor
Status: Open
Location: src/difflore/api/routes/v1/governance.py:264-330; src/difflore/core/config.py:129

`retention_days_audit_events` is defined in settings and documented in `.env.example`, but retention never purges audit events; audit events are excluded from the retention query and `retention_days_audit_events` is unused in code. Also the retention endpoint returns only counts and has no authentication/role restriction (covered in Finding 2).

Expected:
- Either implement audit-event retention using the configured value or remove the unused setting and document that audit events are retained indefinitely.

Evidence:
- `grep -rn "retention_days_audit" src tests docs` matches only `config.py:129`.
- `run_data_retention` only deletes `Conversation`, `IndexingJob`, `ToolExecution`, and `UsageRecord`.

## Finding 13

Severity: Minor
Status: Open
Location: tests/unit/test_security_hardening.py:48-82,120-171

The security tests are weaker than the work item claims. The "prompt injection" test only checks that `ReadOnlyToolRegistry` rejects registering mutating tools; it does not test that embedded instructions in repository content or retrieved chunks are treated as untrusted data or cannot alter agent behavior. The "cross-tenant" test covers only a subset of endpoints, missing the gaps in Finding 2. Path traversal tests only exercise `LocalArtifactStorage` and `resolve_safe_repo_path`, not API path filters.

Expected:
- Security tests should exercise prompt-injection content through the agent/retrieval path (or at least verify untrusted-content delimiting and absence of mutating execution), and cover cross-tenant access across all tenant-scoped endpoints.

Evidence:
- `test_prompt_injection_cannot_access_mutating_tools` only inspects `ReadOnlyToolRegistry` tool names and `register` rejection.
- `test_cross_tenant_access_forbidden` checks `/workspaces`, `/workspaces/{id}/members`, `/workspaces/{id}/export`, `/usage/summary?workspace_id=`, `/audit/events?workspace_id=`, and `DELETE /repositories/{id}` only.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work item — Production Docker images and Compose profiles: FAIL — published ports are fixed, but the documented `.env.example` flow resolves `AUTH_ENABLED=false` in the production config and Docker secrets are not mounted (Findings 14, 16).
- Work item — Reverse proxy/TLS termination and secure secret injection: FAIL — Caddy blocks public `/metrics`; secret injection is incomplete because Compose mounts no `/run/secrets` and the bootstrap placeholder is accepted (Findings 15, 16).
- Work item — Authentication and workspace membership management: FAIL — token gate, bootstrap check, and most RBAC are added, but production auth can be disabled by the documented env file, the bootstrap placeholder is public, and `POST /jobs` still allows cross-tenant `repository_id` (Findings 1, 2, 14, 15).
- Work item — Per-user and per-workspace rate limits: PASS — workspace limiting now checks verified membership.
- Work item — Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task: PASS — `/fix`, `/docs`, `/pr` now record estimated tokens and tool calls; `/ask` and indexing record usage.
- Work item — Metrics, traces, structured audit events, and alertable health checks: FAIL — worker job/DLQ counters now sync to Redis, but worker `record_usage` token/cost/tool-call/latency metrics remain in process only (Finding 8).
- Work item — Retry policies and dead-letter handling for background jobs: PASS — scheduler enabled and delayed retries scheduled; `next_retry_at` is now consumed via `enqueue_in`.
- Work item — Data retention, deletion, export, and repository disconnect flows: PASS — audit-event retention implemented; disconnect audit identifies repo id and cleanup failures are surfaced.
- Work item — Backup/restore procedures for PostgreSQL and Qdrant: PASS (checksum path fixed and covered by a test; live PostgreSQL/Qdrant backup/restore was not run).
- Work item — Security tests for prompt injection, path traversal, secret leakage, command injection, and cross-tenant access: PASS — tests expanded and passing; remaining uncovered gaps are captured in Findings 2, 14, 15, 16.
- Work item — Document resource requirements and Docker Compose operations: FAIL — resource table exists, but the runbook omits `AUTH_BOOTSTRAP_SECRET` and claims `/run/secrets` injection while Compose mounts no secrets (Findings 15, 16).
- Deliverable — Production-oriented Docker Compose configuration: FAIL — published ports fixed, but production defaults can disable auth and secrets are not mounted (Findings 14, 16).
- Deliverable — Operations runbook: FAIL — substantive, but missing bootstrap secret and inaccurate Docker secret instructions (Findings 15, 16).
- Deliverable — Security review report: FAIL — claims `AUTH_ENABLED=true` in production and Docker secrets supported, contradicted by `.env.example` interpolation and missing Compose secret mounts (Findings 14, 16).
- Deliverable — Cost and usage report: PASS — token/cost telemetry now populated for `/fix`, `/docs`, `/pr`; values are estimates.
- Deliverable — Disaster recovery procedure: PASS — checksum path mismatch fixed; live restore not verified.
- Exit Criterion — Clean environment can deploy and operate Difflore using Docker: FAIL — documented `cp .env.example .env` deploy resolves `AUTH_ENABLED=false`, has no Compose secret mount, and live `docker compose up`/backup/restore was not verified.
- Exit Criterion — Security, observability, backup, and recovery procedures are documented and tested: FAIL — production auth disabled under the documented flow; worker usage metrics still missing from `/metrics`; live backup/restore not tested.
- Exit Criterion — System can explain who did what, against which repository and commit, and at what cost: FAIL — most attribution improved, but cross-tenant job submission remains and worker usage metrics are not visible on `/metrics`.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `122 passed, 1 skipped, 3 warnings in 12.41s` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `docker compose ... config | awk ... published` -> only `proxy` publishes `80` and `443`
- `docker compose --env-file <temp copy of .env.example> -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config | grep -n 'AUTH_ENABLED\|AUTH_BOOTSTRAP_SECRET'` -> `AUTH_BOOTSTRAP_SECRET: replace-with-bootstrap-secret`, `AUTH_ENABLED: "false"`
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- Temp-script `Settings` check with `.env` placeholder and `/secrets/auth_secret_key` -> `precedence: auth_secret_value= secret-from-docker-file`; `bootstrap_placeholder_accepted=YES`; `insecure_auth_secret_accepted=NO ValidationError`
- Live Docker build/up and live PostgreSQL/Qdrant backup/restore were not run in this round.

### Prior Findings Status
- Finding 1 (from Round 1): Open — `POST /api/v1/auth/tokens` now checks `X-Auth-Bootstrap-Secret` (`workspaces.py:91-104`), but `.env.example:84` sets the public placeholder `replace-with-bootstrap-secret`; `Settings` guard rejects only insecure `auth_secret_key` (`config.py:175-182`), and a temp check returned `bootstrap_placeholder_accepted=YES`. Docs never mention `AUTH_BOOTSTRAP_SECRET`.
- Finding 2 (from Round 1): Open — most endpoints now enforce membership, but `POST /api/v1/jobs` (`jobs.py:45-68`) accepts an arbitrary `repository_id`/`branch_id` without checking it belongs to the caller's workspace; `RepositoryIndexer.index_repository` (`rag/indexer.py:126`) loads the repository by id with no workspace check, so a member of workspace A can submit a job in A targeting workspace B's repository. `register_repository` also creates repos in the default workspace when `workspace_id` is omitted without membership verification (`repositories.py:67-74`).
- Finding 3 (from Round 1): Resolved — merged Compose config publishes only `proxy` ports `80`/`443`; internal services no longer publish `5432`, `6379`, `6333/6334`, or `8000`.
- Finding 4 (from Round 1): Resolved — file secrets now override `.env` placeholders (`config.py:151-173`) and the startup guard rejects default/placeholder `auth_secret_key` (`config.py:175-182`); temp check confirmed file value wins and placeholder raises `ValidationError`.
- Finding 5 (from Round 1): Resolved — worker runs `with_scheduler=True` (`worker/main.py:23`) and failure path schedules delayed retries with `Queue.enqueue_in` (`worker/tasks.py:161-173`). Residual note: `enqueue_in` failures are swallowed by a bare `except` and not exercised by tests.
- Finding 6 (from Round 1): Resolved — `scripts/backup.sh:29` writes basename checksums inside the backup dir, matching `scripts/restore.sh:20`; `test_backup_restore_checksum_paths` passes (though it duplicates shell commands rather than executing the scripts; live restore not run).
- Finding 7 (from Round 1): Resolved — `/fix`, `/docs`, and `/pr` now record estimated `prompt_tokens`, `completion_tokens`, and `tool_calls_count` in `record_usage` (`fix.py:51-63`, `docs.py:73-85`, `pr.py:59-68`).
- Finding 8 (from Round 1): Open — job/DLQ counters are synced to Redis and merged into API `/metrics`, but `record_usage` (`cost.py:116-142`) still increments `difflore_llm_tokens_total`, `difflore_llm_cost_usd_total`, `difflore_tool_calls_total`, and `difflore_task_latency_ms` only in process; `sync_counter_to_redis` is called only in `worker/tasks.py:107,140,180` for job counters, so worker indexing usage/latency metrics remain absent from API `/metrics` while `docs/operations-runbook.md:46` lists them.
- Finding 9 (from Round 1): Resolved — `docker/Caddyfile:20-22` adds `@metrics path /metrics` and `respond @metrics 403`.
- Finding 10 (from Round 1): Resolved — `middleware.py` now applies workspace rate limiting only when the bearer principal is a verified member via `get_user_workspace_ids`.
- Finding 11 (from Round 1): Resolved — Qdrant cleanup exceptions increment `difflore_qdrant_cleanup_failures_total`, audit outcome becomes `partial`, and `target_summary` includes `repo_id=<uuid>` (the structural `repository_id` field remains `None`).
- Finding 12 (from Round 1): Resolved — retention now deletes expired `AuditEvent` rows using `retention_days_audit_events` (`governance.py:311,336,345`).
- Finding 13 (from Round 1): Resolved — security tests now exercise orchestrator prompt injection, expanded cross-tenant endpoints, and backup/restore checksum paths; tests pass.

### Findings

## Finding 14

Severity: Critical
Status: Open
Location: .env.example:82; docker-compose.prod.yml:58-60; docker-compose.yml:42; docs/operations-runbook.md:20-21; docs/security-review.md:8

Following the documented deployment (`cp .env.example .env` then `docker compose -f docker-compose.yml -f docker-compose.prod.yml ... up -d`) produces `AUTH_ENABLED: "false"` in the merged production config. Base Compose loads `.env` via `env_file`, and Compose interpolation of `${AUTH_ENABLED:-true}` takes the `.env.example` value `false`. Authentication is therefore disabled in production by default, and the security review claim `AUTH_ENABLED=true` in production is false.

Expected:
- Production Compose must force `AUTH_ENABLED=true` (not inherit `false` from `.env.example`), and the example/runbook must not set `AUTH_ENABLED=false` as the default production value without overriding it. Production startup should fail fast if auth is disabled by configuration.

Evidence:
- `docker compose --env-file <copy of .env.example> -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config` output included `AUTH_ENABLED: "false"` and `AUTH_BOOTSTRAP_SECRET: replace-with-bootstrap-secret`.
- `.env.example:82` is `AUTH_ENABLED=false`; `docker-compose.prod.yml:58` is `AUTH_ENABLED: ${AUTH_ENABLED:-true}`; `docs/operations-runbook.md:20` instructs `cp .env.example .env`.

## Finding 15

Severity: Major
Status: Open
Location: src/difflore/core/config.py:175-182; src/difflore/api/routes/v1/workspaces.py:91-104; .env.example:84; docs/operations-runbook.md:35-38

The bootstrap secret that gates token minting has a publicly documented placeholder (`replace-with-bootstrap-secret` in `.env.example:84`) and no startup guard rejects it. `Settings` only rejects insecure `auth_secret_key` values. If an operator enables auth and changes only `AUTH_SECRET_KEY` (as the startup error instructs), token issuance remains open to anyone using the known placeholder header. The runbook's Secret Injection section also omits `auth_bootstrap_secret` entirely.

Expected:
- Placeholder/default `auth_bootstrap_secret` must be rejected when auth is enabled, and the runbook must document how to set `AUTH_BOOTSTRAP_SECRET` or mount `/run/secrets/auth_bootstrap_secret`.

Evidence:
- Temp check: `Settings(auth_enabled=True, auth_secret_key="a-strong-secret", auth_bootstrap_secret="replace-with-bootstrap-secret")` -> `bootstrap_placeholder_accepted=YES`.
- `config.py:175-182` checks only `auth_secret_key` against `insecure_defaults`.
- `grep -rn 'AUTH_BOOTSTRAP_SECRET\|bootstrap' docs/` returned no matches.

## Finding 16

Severity: Major
Status: Open
Location: docker-compose.prod.yml:55-100; docs/operations-runbook.md:35-38; docs/security-review.md:12

Production Compose sets `SECRETS_DIR=/run/secrets` but declares no top-level `secrets:` section and mounts no `/run/secrets` volume into `api`, `worker`, or `bot`. The runbook and security report claim Docker secrets at `/run/secrets/*` are supported, but the file-secret loader cannot find any secret files in the containers as configured. Only `.env` values are actually available unless an operator manually edits the Compose file.

Expected:
- Production Compose should declare/mount the supported secrets (or document the required mount) so `/run/secrets/<field>` or `*_FILE` injection actually works in the Docker deployment.

Evidence:
- `grep -rn 'secrets\|/run/secrets' docker-compose.yml docker-compose.prod.yml` matches only `SECRETS_DIR: /run/secrets` environment lines; there is no `secrets:` block and no `/run/secrets` volume mount.
- `docs/operations-runbook.md:37-38` states secrets can be injected via Docker secrets (`SECRETS_DIR=/run/secrets`) or `<ENV_NAME>_FILE` paths.

## Finding 17

Severity: Minor
Status: Open
Location: tests/unit/test_m09_hardening.py:398-421

The backup/restore checksum test re-creates the `sha256sum` shell commands in the test instead of executing `scripts/backup.sh`/`scripts/restore.sh`; it would still pass if the scripts were changed back to a broken path format. Live backup/restore was also not run, so the end-to-end procedures remain unverified.

Expected:
- At least one test should invoke the actual scripts (with stubbed `docker`/`pg_dump`/`pg_restore`/`curl` commands in a temp PATH) or extract and run the script's checksum logic so script regressions are caught.

Evidence:
- `test_backup_restore_checksum_paths` runs `subprocess.run('cd "backups/..." && sha256sum ...')` directly and never calls `scripts/backup.sh` or `scripts/restore.sh`.

## Review Round 3

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work item — Production Docker images and Compose profiles: FAIL — ports, secret mounts, and API auth are fixed, but production worker and bot crash on the new `difflore_env=production` + `auth_enabled=False` startup guard (Finding 18).
- Work item — Reverse proxy/TLS termination and secure secret injection: PASS — Caddy blocks public `/metrics`; `./secrets:/run/secrets:ro` is mounted into `api`/`worker`/`bot`; file secrets override placeholders and placeholder secrets are rejected.
- Work item — Authentication and workspace membership management: PASS — token issuance requires bootstrap secret, production API forces auth, RBAC covers jobs/repositories/usage/audit/retention, and `POST /jobs` validates repository/branch workspace ownership.
- Work item — Per-user and per-workspace rate limits: PASS — workspace limiting checks verified membership.
- Work item — Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task: PASS — `/fix`, `/docs`, `/pr` and indexing record usage/tokens; worker usage counters and summaries sync to Redis.
- Work item — Metrics, traces, structured audit events, and alertable health checks: PASS — cross-process worker metrics merge into `/metrics`; `/metrics` is blocked at Caddy (see Minor test gap in Finding 19).
- Work item — Retry policies and dead-letter handling for background jobs: PASS — scheduler enabled and delayed retries scheduled.
- Work item — Data retention, deletion, export, and repository disconnect flows: PASS — audit retention implemented; disconnect audit identifies repo id and cleanup failures are surfaced.
- Work item — Backup/restore procedures for PostgreSQL and Qdrant: PASS — actual scripts execute with stubbed binaries in tests and checksum verification passes; live backup/restore was not run.
- Work item — Security tests for prompt injection, path traversal, secret leakage, command injection, and cross-tenant access: PASS — tests expanded and passing; the Compose worker/bot startup gap is covered by Finding 18.
- Work item — Document resource requirements and Docker Compose operations: PASS (with caveat) — runbook documents resources, bootstrap secret, and secret mounts; line 37's claim that production Compose enforces `AUTH_ENABLED=true` is currently inaccurate for worker/bot (Finding 18).
- Deliverable — Production-oriented Docker Compose configuration: FAIL — worker/bot production environment omits `AUTH_ENABLED=true` and now fails startup validation (Finding 18).
- Deliverable — Operations runbook: PASS — substantive; caveat above tied to Finding 18.
- Deliverable — Security review report: PASS — claims now match the merged proxy/port/secret configuration.
- Deliverable — Cost and usage report: PASS — token/cost telemetry populated for all commands.
- Deliverable — Disaster recovery procedure: PASS — checksum path fixed and script test added; live restore not verified.
- Exit Criterion — Clean environment can deploy and operate Difflore using Docker: FAIL — documented production flow starts `api` but `worker` and `bot` reject `DIFFLORE_ENV=production` with `auth_enabled=False`; live `docker compose up` not run.
- Exit Criterion — Security, observability, backup, and recovery procedures are documented and tested: PASS — tests cover security, metrics sync, and script execution with stubs; live external-service restore not run.
- Exit Criterion — System can explain who did what, against which repository and commit, and at what cost: PASS — RBAC, audit attribution, and usage/cost records are implemented and tested.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `122 passed, 1 skipped, 3 warnings in 12.53s` (exit 0)
- `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `docker compose ... config | grep -nE 'AUTH_ENABLED|AUTH_BOOTSTRAP_SECRET|published|/run/secrets'` -> `AUTH_ENABLED: "true"` only for `api`; `/run/secrets` mounted for `api`/`worker`/`bot`; only `proxy` ports `80`/`443` published; worker and bot services show `DIFFLORE_ENV: production` and no `AUTH_ENABLED` override
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- Temp-script `Settings` check with `difflore_env="production", auth_enabled=False` and strong secret files -> rejected: `auth_enabled must be True when difflore_env=production`
- Live Docker build/up and live PostgreSQL/Qdrant backup/restore were not run in this round.

### Prior Findings Status
- Finding 1 (from Round 1; open in Round 2): Resolved — `POST /api/v1/auth/tokens` requires `X-Auth-Bootstrap-Secret`, the startup guard rejects missing/placeholder `auth_bootstrap_secret` when auth is enabled (`config.py:186-194`), and `test_settings_loads_docker_secrets` covers placeholder rejection.
- Finding 2 (from Round 1; open in Round 2): Resolved — `jobs.py:57-91` validates `repository_id`/`branch_id` workspace ownership and roles; `repositories.py:72-76` enforces role for default-workspace registration; `test_cross_tenant_access_forbidden` asserts `403` for cross-workspace job submission and default-workspace repo registration.
- Finding 8 (from Round 1; open in Round 2): Resolved — `record_usage` syncs token/cost/tool counters and latency summaries to Redis (`cost.py:125,138,151,163`), worker passes `redis_client=active_redis` (`tasks.py:114`), and `render_prometheus` merges shared counters/summaries. Minor test-isolation gap noted in Finding 19.
- Finding 14 (from Round 2): Resolved — `docker-compose.prod.yml:58` forces `AUTH_ENABLED: "true"` on `api`, the guard rejects production with auth disabled (`config.py:179`), and `test_settings_loads_docker_secrets` covers it. Worker/bot startup failure is a new Finding 18.
- Finding 15 (from Round 2): Resolved — guard rejects placeholder `auth_bootstrap_secret` (`config.py:186-194`), and `docs/operations-runbook.md:40` documents the bootstrap secret.
- Finding 16 (from Round 2): Resolved — `docker-compose.prod.yml:63,85,107` mounts `./secrets:/run/secrets:ro` into `api`, `worker`, and `bot`; runbook updated; `secrets/.gitkeep` exists and `secrets/*` is gitignored.
- Finding 17 (from Round 2): Resolved — `test_backup_restore_scripts_with_stubbed_binaries` executes the actual scripts with stubbed binaries; test passes.
- Findings 3–7 and 9–13 (from Round 1): Remained Resolved in Round 2; no regressions observed in Round 3.

### Findings

## Finding 18

Severity: Major
Status: Open
Location: docker-compose.prod.yml:77-108; src/difflore/core/config.py:179-180; src/difflore/worker/main.py:18; src/difflore/bot/discord_bot.py:621; docs/operations-runbook.md:37

Production Compose sets `DIFFLORE_ENV: production` on `worker` and `bot` but forces `AUTH_ENABLED: "true"` only on `api`. Base Compose loads `.env` for `worker` and `bot`; `.env.example` sets `AUTH_ENABLED=false`, and a local `.env` that omits `AUTH_ENABLED` defaults to `false`. The new startup guard rejects `difflore_env=production` with `auth_enabled=False`, so `worker` and `bot` fail to start with `ValueError: auth_enabled must be True when difflore_env=production` even when strong secret files are mounted. The documented production deploy therefore starts only `api`; the runbook claim that production Compose enforces `AUTH_ENABLED=true` is not true for `worker`/`bot`.

Expected:
- Either set `AUTH_ENABLED: "true"` (or equivalent) on `worker` and `bot` in `docker-compose.prod.yml` so all production services satisfy the guard, or scope the production guard to processes that require authentication. Add a Compose-config or settings test that checks every production service can start with the documented config.

Evidence:
- `docker-compose.prod.yml:56-58` (api) has `DIFFLORE_ENV: production` plus `AUTH_ENABLED: "true"`; `:80-82` (worker) and `:104-105` (bot) have `DIFFLORE_ENV: production` with no `AUTH_ENABLED`.
- `config.py:179-180`: `if self.difflore_env.lower() == "production" and not self.auth_enabled: raise ValueError(...)`.
- Temp check with `Settings(difflore_env="production", auth_enabled=False, secrets_dir=<strong secrets>)` returned `REJECTED: auth_enabled must be True when difflore_env=production`.
- `.env.example:82` is `AUTH_ENABLED=false`; `docs/operations-runbook.md:20` instructs `cp .env.example .env` and `:37` claims production Compose enforces `AUTH_ENABLED=true`.

## Finding 19

Severity: Minor
Status: Open
Location: tests/unit/test_m09_hardening.py:375-410

The metrics sync test calls `record_usage(..., redis_client=fake_redis)` inside the API test process, where the same global `metrics_registry` is rendered by `/metrics`. The assertions for `difflore_llm_tokens_total` and `difflore_task_latency_ms_sum` can therefore pass from the local API registry even if `record_usage` failed to sync to Redis; it does not isolate cross-process sync. The shared-counter path is only truly exercised by the `difflore_jobs_total` sync call.

Expected:
- Verify shared `record_usage` metric rendering with a separate registry/process stand-in (for example clear or avoid local registry increments, or assert only the shared hash contents plus rendering with `redis_client=fake_redis`).

Evidence:
- Test snippet: `record_usage(db, task_type="index", ..., redis_client=fake_redis)` runs in the test process; then `client.get("/metrics")` renders `metrics_registry.render_prometheus(redis_client=...)`, which includes the local `_counters`/`_hist_sum` entries created by that same call (`observability.py:191-218`).

## Review Round 4

Status: APPROVED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work item — Finalize production Docker images and Compose profiles: PASS — `docker-compose.prod.yml` now supplies `AUTH_ENABLED: "true"` to `api`, `worker`, and `bot`, and only `proxy` publishes ports `80`/`443`.
- Work item — Reverse proxy/TLS termination and secure secret injection: PASS — Caddy TLS/headers and `/metrics` block are present; `./secrets:/run/secrets:ro` is mounted on all three services; file secrets override placeholders and insecure/placeholder secrets are rejected.
- Work item — Authentication and workspace membership management: PASS — token issuance requires bootstrap secret; workspace RBAC is enforced across repositories, jobs, usage, audit, and retention; cross-workspace job submission and default-workspace repo registration are rejected.
- Work item — Per-user and per-workspace rate limits: PASS — fixed-window Redis limits per IP/user/verified workspace.
- Work item — Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task: PASS — usage records and Prometheus counters/summaries cover `/ask`, `/fix`, `/docs`, `/pr`, and indexing, including worker-to-Redis sync.
- Work item — Metrics, traces, structured audit events, and alertable health checks: PASS — shared Redis metrics merge into `/metrics`; trace/request IDs and audit events are emitted; `/health/alerts` reports dependency/DLQ status.
- Work item — Retry policies and dead-letter handling for background jobs: PASS — scheduler enabled, exponential backoff re-enqueues via `Queue.enqueue_in`, and DLQ replay is covered.
- Work item — Data retention, deletion, export, and repository disconnect flows: PASS — retention covers conversations/jobs/tools/usage/audit; workspace export and audited disconnect are implemented.
- Work item — Backup/restore procedures for PostgreSQL and Qdrant: PASS — backup/restore scripts execute in tests with stubbed binaries and verify checksums; live restore against real services was not run here.
- Work item — Security tests for prompt injection, path traversal, secret leakage, command injection, and cross-tenant access: PASS — tests exist and pass for all listed categories.
- Work item — Document resource requirements and Docker Compose operations: PASS — runbook documents resources, Compose profiles, secret mounting, bootstrap secret, metrics, and DLQ/retention operations.
- Deliverable — Production-oriented Docker Compose configuration: PASS — merged config validates and matches security expectations.
- Deliverable — Operations runbook: PASS — `docs/operations-runbook.md` is complete and consistent with the fixed Compose configuration.
- Deliverable — Security review report: PASS — `docs/security-review.md` claims match inspected code/config.
- Deliverable — Cost and usage dashboard or report: PASS — `docs/cost-usage-report.md` matches implemented telemetry.
- Deliverable — Disaster recovery procedure: PASS — `docs/disaster-recovery.md` matches scripts and checksum flow.
- Exit Criterion — A clean environment can deploy and operate Difflore using Docker: PASS — Compose config validates and all production services satisfy the startup guard; live `docker compose up` was not executed in this review environment.
- Exit Criterion — Security, observability, backup, and recovery procedures are documented and tested: PASS — covered by unit/API tests and stub-based script tests; live external-service restore was not run here.
- Exit Criterion — The system can explain who did what, against which repository and commit, and at what cost: PASS — RBAC, audit attribution, usage records, and cost reporting are implemented and tested.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `123 passed, 1 skipped, 3 warnings in 12.47s` (exit 0)
- `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `docker compose ... config | grep -nE 'AUTH_ENABLED|published|/run/secrets'` -> `AUTH_ENABLED: "true"` appears three times (`api`, `worker`, `bot`); `/run/secrets` target mounted on all three; only `proxy` publishes `80` and `443`
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- Live `docker compose build/up` and live PostgreSQL/Qdrant backup/restore were not run in this review environment.

### Prior Findings Status
- Finding 18 (from Round 3): Resolved — `docker-compose.prod.yml:58,82,106` now sets `AUTH_ENABLED: "true"` on `api`, `worker`, and `bot`; merged config shows three `AUTH_ENABLED: "true"` entries; `test_prod_compose_services_satisfy_settings_guard` passes.
- Finding 19 (from Round 3): Resolved — `test_workspace_usage_audit_export_retention_and_metrics` now renders metrics with a fresh `MetricsRegistry()` and `fake_redis`, verifying shared `difflore_jobs_total`, `difflore_llm_tokens_total`, and `difflore_task_latency_ms_sum` without relying on local registry state; test passes.
- Findings 1–17 (from Rounds 1–3): Remain Resolved; no regressions observed in Round 4.

### Findings

No open findings.
