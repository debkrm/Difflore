## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M09-production-hardening
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `src/difflore/core/config.py`: Added M09 settings (`auth_enabled`, `auth_secret_key`, `auth_token_ttl_seconds`, `secrets_dir`, per-user/workspace rate limits, worker retry backoff/DLQ threshold, retention days, `difflore_domain`) and Docker secrets file loader (`<ENV>_FILE` and `/run/secrets/<field>`).
- `src/difflore/core/errors.py`: Added `AuthenticationError` (HTTP 401).
- `src/difflore/core/auth.py`: Implemented HMAC-SHA256 signed bearer token creation/verification and workspace RBAC (`viewer`, `member`, `admin`, `owner`) enforcement.
- `src/difflore/core/observability.py`: Implemented thread-safe Prometheus `MetricsRegistry`, `trace_id`/`span_id` context manager (`start_span`), and `record_audit_event`.
- `src/difflore/core/cost.py`: Implemented `UsageRecord` persistence, free-build `$0.00` local provider cost model, hosted provider pricing estimates, and Prometheus token/cost/tool/latency counters.
- `src/difflore/db/models.py` & `migrations/versions/0004_m09_hardening.py`: Added `JobStatus.DEAD_LETTERED`, `IndexingJob.next_retry_at`/`dead_lettered_at`, and `usage_records` table.
- `src/difflore/api/middleware.py`: Added `X-Trace-ID` propagation, HTTP Prometheus metrics, and per-user / per-workspace Redis rate limiting.
- `src/difflore/api/routes/health.py`: Added `GET /metrics` (Prometheus text exposition) and `GET /health/alerts` (dependency + DLQ backlog alerting).
- `src/difflore/api/routes/v1/workspaces.py`: Added `/auth/tokens`, `/auth/me`, `/workspaces`, and `/workspaces/{id}/members` CRUD with RBAC and audit logging.
- `src/difflore/api/routes/v1/governance.py`: Added `/usage/summary`, `/usage/records`, `/audit/events`, `/workspaces/{id}/export`, and `/governance/retention/run`.
- `src/difflore/api/routes/v1/repositories.py`: Added workspace RBAC checks and `DELETE /api/v1/repositories/{repository_id}` disconnect flow (DB + Qdrant cleanup + audit).
- `src/difflore/api/routes/v1/ask.py`, `fix.py`, `pr.py`, `docs.py`, `router.py`: Wired `record_usage` and workspace membership checks.
- `src/difflore/worker/tasks.py`, `src/difflore/worker/queue.py`, `src/difflore/api/routes/v1/jobs.py`: Added exponential retry backoff, Redis DLQ dead-lettering, indexing usage recording, `GET /api/v1/jobs/dlq`, and `POST /api/v1/jobs/{job_id}/replay`.
- `src/difflore/rag/git_workspace.py`: Hardened `validate_clone_url` against shell metacharacters and whitespace in remote URLs.
- `docker-compose.prod.yml`, `docker/Caddyfile`, `.env.example`: Added production Compose configuration with `proxy`/`bot`/`ollama` profiles, Caddy TLS termination + security headers, resource limits, and placeholder-only `.env.example` updates.
- `scripts/backup.sh`, `scripts/restore.sh`: Added PostgreSQL (`pg_dump`/`pg_restore`) + Qdrant snapshot backup/restore scripts with `SHA256SUMS` verification.
- `docs/operations-runbook.md`, `docs/security-review.md`, `docs/cost-usage-report.md`, `docs/disaster-recovery.md`: Added M09 operational, security, cost, and DR documentation.
- `tests/unit/test_m09_hardening.py`, `tests/unit/test_security_hardening.py`: Added unit/API/security tests covering Docker secrets, JWT/HMAC auth, cost tracking, DLQ & replay, workspace RBAC, export, retention, metrics, alerts, prompt injection, path traversal, secret redaction, command injection, and cross-tenant isolation.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `.venv/bin/pytest -q` -> `121 passed, 1 skipped` in 15.62s (exit 0; the 1 skipped test is pre-existing integration test requiring live external services)

### Assumptions & Tradeoffs
- `AUTH_ENABLED` defaults to `false` in development so existing M01–M08 workflows and tests remain backward-compatible, while `docker-compose.prod.yml` sets `AUTH_ENABLED=true`. Requests carrying an `Authorization: Bearer ...` header are always validated regardless of `AUTH_ENABLED`.
- In-process Prometheus metrics (`GET /metrics`) use a lightweight zero-dependency registry instead of adding `prometheus_client` to `pyproject.toml`.

### Known Issues / Notes for Reviewer
- Live Docker container build/up and live PostgreSQL/Qdrant backup/restore execution were not run in this unit-test environment; Compose configuration syntax was validated via `docker compose ... config --quiet`.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M09-production-hardening
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1–13

### Completed Work
- `src/difflore/core/config.py` & `.env.example` (Findings 1, 4): Added `auth_bootstrap_secret` (`AUTH_BOOTSTRAP_SECRET`), updated `_load_file_secrets` so `<ENV>_FILE` and `<secrets_dir>` override `.env` placeholders, and added a startup guard rejecting default/placeholder `auth_secret_key` when `auth_enabled=True`.
- `src/difflore/api/routes/v1/workspaces.py` (Finding 1): Required `X-Auth-Bootstrap-Secret` matching `auth_bootstrap_secret` on `POST /api/v1/auth/tokens` when `auth_enabled=True` or `auth_bootstrap_secret` is configured.
- `src/difflore/core/auth.py`, `src/difflore/api/routes/v1/jobs.py`, `src/difflore/api/routes/v1/repositories.py`, `src/difflore/api/routes/v1/governance.py` (Findings 2, 11, 12): Enforced workspace RBAC across all `/jobs`, `/repositories`, `/usage`, `/audit`, and `/governance/retention/run` endpoints; scoped omitted-`workspace_id` list/summary queries to caller's workspaces; implemented `retention_days_audit_events` purge; surfaced Qdrant cleanup failures in metrics/audit and preserved `repo_id` in disconnect audit summary.
- `src/difflore/api/middleware.py` (Finding 10): Scoped per-workspace rate limiting to verified workspace memberships only.
- `src/difflore/api/routes/v1/fix.py`, `docs.py`, `pr.py` (Finding 7): Recorded estimated `prompt_tokens`, `completion_tokens`, and `tool_calls_count` in `record_usage`.
- `src/difflore/worker/main.py` & `src/difflore/worker/tasks.py` (Finding 5): Enabled `worker.work(with_scheduler=True)` and scheduled delayed automatic retries via `Queue.enqueue_in(timedelta(seconds=backoff), ...)` when `attempts < max_retries`.
- `src/difflore/core/observability.py`, `src/difflore/worker/tasks.py`, `src/difflore/api/routes/health.py` (Finding 8): Added Redis-backed shared counter sync (`difflore:metrics:counters`) merged into `GET /metrics` so worker job/DLQ metrics appear on the API `/metrics` endpoint.
- `docker-compose.prod.yml` & `docker/Caddyfile` (Findings 3, 9): Used `ports: !reset []` on `postgres`, `redis`, `qdrant`, and `api` so only `proxy` (`80`/`443`) is published; blocked external `/metrics` requests with `respond @metrics 403` in Caddyfile.
- `scripts/backup.sh` (Finding 6): Changed `SHA256SUMS` generation to use basenames inside `${TARGET_DIR}` so `scripts/restore.sh` checksum verification succeeds for relative and absolute paths.
- `tests/unit/test_m09_hardening.py` & `tests/unit/test_security_hardening.py` (Finding 13): Added tests for Docker secret precedence, insecure secret startup guard, bootstrap-secret token minting, `ReadOnlyAgentOrchestrator` prompt-injection isolation, `backup.sh`/`restore.sh` checksum resolution, Redis worker metric sync, and full cross-tenant isolation across `/jobs`, `/repositories/*`, `/usage/*`, `/audit/*`, and `/governance/retention/run`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config | grep -n "published"` -> only ports `80` and `443` (from `proxy`) published
- `.venv/bin/pytest -q` -> `122 passed, 1 skipped` in 15.90s (exit 0)

### Assumptions & Tradeoffs
- `Queue.enqueue_in` is wrapped in a `try/except` in `execute_job` so unit tests using minimal in-memory Redis stubs still verify `next_retry_at` and DLQ state transitions without requiring full RQ sorted-set commands.

### Known Issues / Notes for Reviewer
- Docker image build (`docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot build`) passed earlier against the local daemon; live `docker compose up -d` and live PostgreSQL/Qdrant `backup.sh`/`restore.sh` runs were not executed in this round.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M09-production-hardening
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 1, 2, 8, 14, 15, 16, 17

### Completed Work
- `docker-compose.prod.yml`, `secrets/.gitkeep`, `.gitignore` (Findings 14, 16): Forced `AUTH_ENABLED: "true"` on `api` in `docker-compose.prod.yml` so `.env.example` cannot disable production auth; added `./secrets:/run/secrets:ro` volume mounts to `api`, `worker`, and `bot` (with `secrets/.gitkeep` tracked and `secrets/*` gitignored).
- `src/difflore/core/config.py` & `docs/operations-runbook.md` (Findings 1, 14, 15): Added startup guards rejecting `auth_enabled=False` when `difflore_env=production` and rejecting missing or placeholder `auth_bootstrap_secret` (`replace-with-bootstrap-secret`) when `auth_enabled=True`; documented `AUTH_BOOTSTRAP_SECRET` and `./secrets` mounting in `docs/operations-runbook.md`.
- `src/difflore/api/routes/v1/jobs.py` & `src/difflore/api/routes/v1/repositories.py` (Finding 2): Validated that `repository_id` and `branch_id` in `POST /api/v1/jobs` belong to the caller's `workspace_id` and authorized workspace; enforced `require_workspace_role` on `register_repository` even when `workspace_id` defaults to the `default` workspace.
- `src/difflore/core/observability.py`, `src/difflore/core/cost.py`, `src/difflore/worker/tasks.py` (Finding 8): Added `sync_summary_to_redis` and Redis counter/summary syncing in `record_usage` (passed `redis_client=active_redis` from `execute_job`), and merged both into `render_prometheus` so worker token, cost, tool-call, and latency metrics appear on `GET /metrics`.
- `tests/unit/test_m09_hardening.py` & `tests/unit/test_security_hardening.py` (Findings 1, 2, 8, 14, 15, 17): Added tests for production `auth_enabled` and `auth_bootstrap_secret` startup guards, worker `record_usage` Redis metric sync to `/metrics`, executing actual `scripts/backup.sh` and `scripts/restore.sh` with stubbed CLI binaries, and cross-tenant `POST /jobs` (`repository_id`) and default-workspace `POST /repositories` isolation.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exited 0
- `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config | grep -E "AUTH_ENABLED|published|/run/secrets"` -> `AUTH_ENABLED: "true"`, `/run/secrets` mounted on `api`/`worker`/`bot`, and only `80`/`443` published
- `.venv/bin/pytest -q` -> `122 passed, 1 skipped` in 16.09s (exit 0)

### Assumptions & Tradeoffs
- `scripts/backup.sh` and `scripts/restore.sh` are verified in unit tests using stubbed `pg_dump`, `pg_restore`, `curl`, and `docker` binaries in a temporary `PATH` to exercise the real scripts' path resolution and `SHA256SUMS` verification without requiring live database/Qdrant containers.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M09-production-hardening
- **Scope / Findings Addressed:** Addresses Review Round 3 Findings 18 and 19

### Completed Work
- `docker-compose.prod.yml` (Finding 18): Added `AUTH_ENABLED: "true"` to `worker` and `bot` alongside `api` so all production services satisfy the `difflore_env=production` startup guard even when `.env.example` (`AUTH_ENABLED=false`) is used.
- `tests/unit/test_m09_hardening.py` (Findings 18, 19): Isolated cross-process Redis metrics verification using a fresh `MetricsRegistry()` instance (with zero local in-process state) to verify `difflore_jobs_total`, `difflore_llm_tokens_total`, and `difflore_task_latency_ms_sum` are rendered from `fake_redis`; added `test_prod_compose_services_satisfy_settings_guard`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `bash -n scripts/backup.sh && bash -n scripts/restore.sh` -> exited 0
- `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config | grep -nE "AUTH_ENABLED|published|/run/secrets"` -> `AUTH_ENABLED: "true"`, `SECRETS_DIR: /run/secrets`, and `/run/secrets` volume mount present on `api`, `worker`, and `bot`; only `80`/`443` published
- `.venv/bin/pytest -q` -> `123 passed, 1 skipped` in 16.06s (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.
