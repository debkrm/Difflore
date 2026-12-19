# Milestone 1 Review Log

> Reviewer-only file. Append `## Review Round 1` below after independently verifying `implementation.md` and Milestone 1 deliverables.

## Review Round 1

Status: APPROVED

- **Date:** 2026-12-19
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — FastAPI app with versioned API routes: PASS — `src/difflore/api/main.py` builds the app; `/health` and `/ready` in `src/difflore/api/routes/health.py`; versioned router `/api/v1` in `src/difflore/api/routes/v1/router.py` with `/api/v1/info` and `/api/v1/jobs*`.
- Work item — Configuration for model, database, GitHub, chat, and storage credentials: PASS — `src/difflore/core/config.py` covers PostgreSQL, Redis, Qdrant, Ollama/Sentence Transformers defaults, optional hosted LLM keys, Discord, GitHub, and artifact storage; credentials use `SecretStr`; `.env.example` has placeholders only.
- Work item — PostgreSQL migrations and core models: PASS — `migrations/versions/0001_initial_schema.py` creates 10 tables (`users`, `workspaces`, `workspace_memberships`, `repositories`, `branches`, `conversations`, `messages`, `indexing_jobs`, `tool_executions`, `audit_events`); Alembic metadata comparison returned `DIFF_COUNT: 0` against `src/difflore/db/models.py`.
- Work item — Redis for caching, distributed locks, rate limiting, job coordination: PASS — `src/difflore/core/redis_client.py` (`CacheStore`, owner-verified Lua `DistributedLock`, fixed-window `RateLimiter`, health check); job coordination uses Redis via RQ.
- Work item — Asynchronous RQ worker: PASS — `src/difflore/worker/main.py` starts `rq.Worker`; `src/difflore/worker/queue.py` submits/retries/cancels; `src/difflore/worker/tasks.py` executes jobs with lock, attempt tracking, and artifact persistence.
- Work item — Dockerfiles and Compose setup (api, worker, postgres, redis, qdrant, mounted artifact volume): PASS — `docker/Dockerfile.api`, `docker/Dockerfile.worker`, `docker-compose.yml` define all services plus `./artifacts:/app/artifacts`; `docker compose config -q` exit 0. Live container startup was not verified because the Docker daemon is unavailable on this host.
- Work item — Structured logging, health checks, request IDs, basic error handling: PASS — JSON `JsonFormatter` with `request_id_var` and `redact_secrets` (`src/difflore/core/logging.py`); `/health`, `/ready`; `RequestIDMiddleware` (`src/difflore/api/middleware.py`); typed errors and handlers (`src/difflore/core/errors.py`).
- Work item — Unit, integration, and end-to-end test conventions: PASS — `tests/unit`, `tests/integration`, `tests/e2e`, shared `tests/conftest.py`, pytest markers in `pyproject.toml`.
- Work item — GitHub Actions CI workflow: PASS — `.github/workflows/ci.yml` runs Ruff check, Ruff format check, `pytest tests/unit -v`, and `docker compose config -q` on pushes to `main` and `milestone/**` and on PRs to `main`; no paid SaaS dependencies.
- Deliverable — Running API with `/health`, `/ready`, versioned namespace: PASS — covered by `tests/unit/test_api_health_and_errors.py` (200/503 readiness, request ID, 429 rate limit, 422 envelope).
- Deliverable — Local `docker compose up` environment: PASS — Compose file is complete and validates; live `docker compose up --build` not executed (Docker daemon unavailable), and real-service path is a test-coverage gap (see Finding 2).
- Deliverable — Database schema and migrations: PASS — upgrade/downgrade/upgrade verified in `tests/integration/test_migrations_and_models.py`; metadata drift check returned 0 differences.
- Deliverable — Background job that can be submitted, tracked, retried, and cancelled: PASS — `JobQueueService` + `execute_job` + `POST/GET /api/v1/jobs`, `POST /{job_id}/retry`, `POST /{job_id}/cancel`; covered by unit and e2e tests.
- Deliverable — GitHub Actions CI workflow file: PASS — `.github/workflows/ci.yml` present with required steps.
- Exit criterion — Entire stack starts with one documented command: PASS — `README.md` documents `docker compose up --build` and the verification curl commands (live run not performed here).
- Exit criterion — Sample job persisted, processed by a worker, and visible through an API endpoint: PASS — `tests/e2e/test_job_lifecycle_e2e.py` exercises submit via HTTP API, worker task execution, GET status/result, retry, and cancel using the real API routes with SQLite and in-memory queue/Redis stands-in.
- Exit criterion — Automated CI checks pass on PRs and pushes without paid SaaS dependencies: PASS — the exact CI commands were run locally and passed; the workflow itself was inspected but not executed on GitHub.
- Scope / free-build guardrails: PASS — no Milestone 2+ functionality (repo ingestion, chunking, embeddings, agent, bot, tools, MCP modules remain package stubs); core runs on local defaults; no paid SaaS dependency.
- Secrets hygiene: PASS — `.env.example` is placeholder-only; `.gitignore` excludes `.env`, `.env.*`, `.venv/`, and artifact outputs; secret scan found only fake tokens in tests.

### Independent Verification Runs
- `.venv/Scripts/ruff.exe check src tests` -> `All checks passed!` (exit 0)
- `.venv/Scripts/ruff.exe format --check src tests` -> `42 files already formatted` (exit 0)
- `.venv/Scripts/pytest.exe tests/unit -v` -> `21 passed, 1 warning in 2.32s` (exit 0)
- `.venv/Scripts/pytest.exe tests -v` -> `23 passed, 1 warning in 3.76s` (exit 0)
- `docker compose config -q` -> valid configuration, no output (exit 0)
- Temporary script upgrading a temp SQLite DB via `alembic.ini` and running `alembic.autogenerate.compare_metadata` against `Base.metadata` -> `DIFF_COUNT: 0` (exit 0)
- Temp directory: copied `.env.example` to `.env` and ran `docker compose -f compose.yml config -q` -> exit 0; all env values parsed, `[TEMPLATE]` line ignored
- Temp directory: loaded `.env.example` via `Settings()` -> `loaded ok: development postgresql+psycopg://difflore:difflore@postgres:5432/difflore` (exit 0)
- Temp directory: loaded `.env` with `OPENAI_API_KEY=` and `GITHUB_TOKEN=` -> both parse as `SecretStr('')`, `is_none: False` (exit 0)
- `docker info` -> exit 1 (Docker Desktop daemon not running); live `docker compose up --build` therefore not run
- `grep -rnE "TODO|FIXME|XXX|HACK|NotImplemented" src tests migrations docker-compose.yml docker .github` -> only `tests/conftest.py:112` (`NotImplementedError("Unsupported Lua script in FakeRedis")`, intentional test-double guard) (exit 0)
- `grep -rnE "ghp_...|github_pat_...|sk-..." .env.example docker-compose.yml src tests migrations` -> matches only fake token fixtures in `tests/unit/test_config_and_logging.py`; no real secrets (exit 0)
- `git status --short` and `git diff --stat` -> 6 modified files and new M1 source/test/config files matching `implementation.md`; no unexpected files, no `.env` or real artifacts present (exit 0)

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/worker/queue.py:43-60, 92-113; src/difflore/api/routes/v1/jobs.py:27-37

`submit_job` commits the `IndexingJob` row as `queued` before calling `self.queue.enqueue(...)`. If enqueue raises a Redis error, the API returns 503 via `ServiceUnavailableError`, but the database row remains `queued` with `rq_job_id=None` and no queue entry exists. `retry_job` only accepts `failed` or `cancelled` jobs, so the orphaned row cannot be retried directly (it must be cancelled first). The same ordering exists in `retry_job`, which commits `queued` before enqueue.

Expected:
- On enqueue failure, leave the job in a state that can be retried, or mark it `failed` with `error_message` (and/or roll back the status change), so tracked state matches queue state.

Evidence:
- `src/difflore/worker/queue.py:47-56`: `session.commit()` ... `rq_job = self.queue.enqueue(...)`; `job.rq_job_id = rq_job.id`; `session.commit()`.
- `src/difflore/worker/queue.py:81-89`: retry guard rejects anything not in `{failed, cancelled}`.
- `src/difflore/api/routes/v1/jobs.py:34-37`: catches `RedisError` and raises `ServiceUnavailableError` without reconciling the committed job row.

## Finding 2

Severity: Minor
Status: Open
Location: tests/e2e/test_job_lifecycle_e2e.py:53-103; tests/integration/test_migrations_and_models.py:31-36

The integration and e2e suites use SQLite, `FakeRedis`, an in-memory queue stub, and call the captured task function directly (`queued_task.func(...)`). No test exercises a real RQ `Worker`, real Redis serialization/fetch/cancel, or PostgreSQL. The production RQ path (`Queue.enqueue` -> Redis -> `Worker` -> `execute_job` deserialization) and PostgreSQL-specific DDL are therefore unverified by the test suite, and live `docker compose up --build` could not be run in this environment (Docker daemon unavailable).

Expected:
- Provide at least one service-backed integration test path gated on `TEST_DATABASE_URL`/`REDIS_URL` (or runnable in Docker Compose/CI with service containers) that covers a real RQ worker round-trip and PostgreSQL migration, or explicitly document this as a known verification gap with manual verification steps.

Evidence:
- `tests/e2e/test_job_lifecycle_e2e.py:60`: `monkeypatch.setattr(queue_module, "Queue", _InMemoryQueue)`; line 102: `queued_task.func(...)` invoked directly.
- `tests/integration/test_migrations_and_models.py:33-36`: defaults to `sqlite+pysqlite:///...` when `TEST_DATABASE_URL` is unset.
- `docker info` -> exit 1 in this review session, so the stack was not started live.

## Finding 3

Severity: Nit
Status: Open
Location: src/difflore/core/config.py:50-62; .env.example:28-37

Secret fields are typed `SecretStr | None` with default `None`, but when `.env` copied from `.env.example` contains empty entries (`OPENAI_API_KEY=`, `GITHUB_TOKEN=`, `DISCORD_BOT_TOKEN=`, etc.), pydantic-settings parses them as `SecretStr('')` rather than `None`. Any future adapter that checks `settings.openai_api_key is not None` would treat a blank placeholder as a configured credential.

Expected:
- Normalize empty-string secret values to `None` (for example, a field validator), or document that consumers must check `.get_secret_value()`.

Evidence:
- Temp `.env` with `OPENAI_API_KEY=` and `GITHUB_TOKEN=` loaded via `Settings()` -> `openai: SecretStr('') is_none: False`, `github: SecretStr('') is_none: False`.
- `src/difflore/core/config.py:50`: `openai_api_key: SecretStr | None = Field(default=None)`.

No Critical or Major findings. All deliverables and exit criteria pass, and Milestone 1 is approved. Findings 1–3 are Minor/Nit and do not block advancement to Milestone 2.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-19
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Prior Round 1 Finding 1 (enqueue failure leaves job stuck `queued`): PASS — `_enqueue_or_fail` in `src/difflore/worker/queue.py:31-54` marks the job `failed` with redacted `error_message` and `completed_at` when `queue.enqueue` raises, then re-raises; both `submit_job` and `retry_job` use it; new unit test `test_enqueue_failure_marks_job_failed_and_allows_retry` passes.
- Prior Round 1 Finding 2 (no real PostgreSQL/Redis/RQ test path): PASS — new gated test `tests/integration/test_live_services_rq.py` runs Alembic migrations, real Redis/RQ enqueue + cancel, and real `rq.SimpleWorker(..., burst=True)` execution with artifact check when `TEST_DATABASE_URL` and `TEST_REDIS_URL` are set; README documents how to run it; skipped locally because the Docker daemon is unavailable.
- Prior Round 1 Finding 3 (blank secret env values parsed as `SecretStr('')`): PASS — `_empty_string_to_none` validator in `src/difflore/core/config.py:65-77` normalizes blank values to `None` for all six optional secret/string fields; temp `.env` check returns `None` for all four tested fields; new unit test passes.
- Deliverables and exit criteria remain met: PASS — no deliverable or exit criterion regressed; full test suite, lint, format, and Compose validation pass.
- Scope / free-build / secrets guardrails: PASS — Round 2 changes touch only `src/difflore/worker/queue.py`, `src/difflore/core/config.py`, `README.md`, `tests/unit/test_jobs_unit.py`, `tests/unit/test_config_and_logging.py`, and the new `tests/integration/test_live_services_rq.py`; no M2+ scope, no real secrets, no paid SaaS dependencies.

### Independent Verification Runs
- `.venv/Scripts/ruff.exe check src tests` -> `All checks passed!` (exit 0)
- `.venv/Scripts/ruff.exe format --check src tests` -> `43 files already formatted` (exit 0)
- `.venv/Scripts/pytest.exe tests/unit -v` -> `23 passed, 1 warning in 2.82s` (exit 0)
- `.venv/Scripts/pytest.exe tests -v` -> `25 passed, 1 skipped, 1 warning in 3.37s` (exit 0); the skipped test is `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset
- `docker compose config -q` -> valid configuration, no output (exit 0)
- Temp directory with `.env` containing blank `OPENAI_API_KEY`, `GITHUB_TOKEN`, `DISCORD_BOT_TOKEN`, `DISCORD_APPLICATION_ID` loaded via `Settings()` -> all four are `None` (exit 0)
- `docker info` -> exit 1 (Docker daemon not running); live-service integration test could not be executed against real PostgreSQL/Redis here
- `git status --short` -> only expected M1 modified files, new `tests/integration/test_live_services_rq.py`, and M1 handoff files; no `.env` or real artifacts present (exit 0)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `src/difflore/worker/queue.py:31-54` adds `_enqueue_or_fail`; on enqueue exception it sets `job.status = failed`, `job.error_message = redact_secrets(...)`, `job.completed_at = utc_now()`, commits and re-raises. `submit_job` (line 75) and `retry_job` (line 116) both call it. `tests/unit/test_jobs_unit.py::test_enqueue_failure_marks_job_failed_and_allows_retry` passes and verifies submit failure, retry failure, and successful later retry.
- Finding 2 (from Round 1): Resolved — `tests/integration/test_live_services_rq.py` added with `TEST_DATABASE_URL`/`TEST_REDIS_URL` gate, Alembic upgrade, real RQ queue via `JobQueueService`, cancel-before-worker check, and `SimpleWorker(..., burst=True)` execution verifying job status, result, and artifact. README documents how to run it against `docker compose up -d postgres redis`. Verified it is collected and skips cleanly without env vars; live execution not possible in this session because `docker info` exit 1.
- Finding 3 (from Round 1): Resolved — `src/difflore/core/config.py:65-77` adds `_empty_string_to_none` (`mode="before"`) for all six optional secret/string fields; temp `.env` verification returned `openai: None`, `github: None`, `discord_token: None`, `discord_app: None`; `test_settings_empty_string_secrets_normalize_to_none` passes.

### Findings

No open findings.

All Round 1 findings are resolved. Deliverables, exit criteria, and verification commands pass. Milestone 1 remains approved.

## Review Round 3

Status: APPROVED

- **Date:** 2026-12-19
- **Reviewed Implementation Round:** Round 2 (live Docker verification)
- **Reviewer:** Buffy

### Milestone Gate Check
- Deliverable — Local `docker compose up` environment: PASS — `docker compose up -d --build` exit 0; `api`, `worker`, `postgres`, `redis`, `qdrant` containers running with `api`, `postgres`, `redis` healthy (`docker compose ps`).
- Deliverable — Running API with `/health`, `/ready`, versioned namespace: PASS — live `GET /health` -> HTTP 200 `{"status":"ok",...}`; `GET /ready` -> HTTP 200 `{"status":"ready","dependencies":{"database":{"status":"ok"},"redis":{"status":"ok"},"qdrant":{"status":"ok"},"artifact_storage":{"status":"ok"}}}`; `GET /api/v1/info` -> HTTP 200 `api_version: v1`.
- Exit criterion — Sample job persisted, processed by a worker, and visible through an API endpoint: PASS — live `POST /api/v1/jobs` -> HTTP 202 with `status: queued` and `rq_job_id`; RQ worker logs `Job completed`; `GET /api/v1/jobs/{id}` -> `status: succeeded`, `attempts: 1`, `result_json.echo: live-check`, `artifact_ref: jobs/<id>/result.json`; artifact file present under the mounted `./artifacts` volume.
- Round 1 Finding 2 live test: PASS — `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` passed against real PostgreSQL 16 and Redis 7 containers (`1 passed in 1.83s`).
- Deliverables, exit criteria, scope guardrails, and secrets hygiene: PASS — no application code changed since Round 2; no open findings.

### Independent Verification Runs
- `docker compose up -d --build` -> exit 0; 5 services created, api became healthy, worker started
- `docker compose ps` -> `difflore-api-1`, `difflore-postgres-1`, `difflore-redis-1`, `difflore-qdrant-1`, `difflore-worker-1` all `Up` (api/postgres/redis healthy)
- `curl -s -w "\nHTTP %{http_code}\n" http://localhost:8000/health` -> 200 with `status: ok`
- `curl -s -w "\nHTTP %{http_code}\n" http://localhost:8000/ready` -> 200 with all four dependencies `ok`
- `curl -s -w "\nHTTP %{http_code}\n" http://localhost:8000/api/v1/info` -> 200 with `api_version: v1`, `llm_provider: ollama`, `embedding_provider: sentence_transformers`
- Live job check script (temp file in OS temp dir): `POST /api/v1/jobs` -> 202, `status: queued`, `rq_job_id: difflore-4d262f3c-...`; polled `GET /api/v1/jobs/{id}` -> `status: succeeded`, `attempts: 1`, `result_json.echo: live-check`, `artifact_ref: jobs/4d262f3c-.../result.json`; file existed in `artifacts/jobs/4d262f3c-.../result.json` (exit 0)
- `docker compose logs api worker --tail=30` -> JSON request logs on API; worker logs show `execute_job(...)` started, `Job completed`, `Job OK` (no errors)
- First live test attempt with compose Postgres on `localhost:5432` -> `FAILED`: `psycopg.OperationalError: password authentication failed for user "difflore"`. Cause: host port conflict. `netstat -ano` shows another PostgreSQL process listening on `0.0.0.0:5432` alongside Docker; `docker compose exec postgres psql "host=127.0.0.1 user=difflore password=difflore dbname=postgres" -c "select 1"` succeeded inside the container, confirming container credentials and app wiring are correct.
- Re-run live test against temporary real `postgres:16-alpine` and `redis:7-alpine` containers on alternate ports (`TEST_DATABASE_URL=postgresql+psycopg://difflore:difflore@localhost:15432/difflore_test`, `TEST_REDIS_URL=redis://localhost:16379/0`) -> `1 passed in 1.83s` (exit 0); temp containers removed afterwards
- `.venv/Scripts/pytest.exe tests -q` -> `25 passed, 1 skipped, 1 warning in 3.40s` (exit 0; skip is expected without `TEST_DATABASE_URL`/`TEST_REDIS_URL`)
- Cleanup: dropped `difflore_test` from compose Postgres, removed `artifacts/jobs/<id>/` created by the live check (artifacts dir back to `.gitkeep`); Compose stack left running

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — confirmed in Rounds 1–2.
- Finding 2 (from Round 1): Resolved — gated live test passed against real PostgreSQL 16 + Redis 7; live compose stack job lifecycle verified.
- Finding 3 (from Round 1): Resolved — confirmed in Round 2.

### Findings

No open findings.

Live Docker verification confirms all Milestone 1 deliverables and exit criteria. Milestone 1 remains approved.
