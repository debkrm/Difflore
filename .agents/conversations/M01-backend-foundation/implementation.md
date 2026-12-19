# Milestone 1 Implementation Log

Status: READY FOR REVIEW

> Append `## Implementation Round <N>` below when Milestone 1 deliverables are complete and ready for review. Do not delete or rewrite prior rounds.

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-19
- **Milestone:** M01-backend-foundation
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `.agents/conversations/M01-backend-foundation/milestone.md`: Created Milestone 1 handoff contract matching `MILESTONES.md`.
- `pyproject.toml`: Configured runtime dependencies (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `psycopg[binary]`, `redis`, `rq`, `httpx`) and dev tooling (`pytest`, `ruff`) with pytest markers (`unit`, `integration`, `e2e`) and Ruff lint/format rules.
- `.env.example`: Updated placeholder-only environment configuration for PostgreSQL, Redis/RQ, Qdrant, local Ollama/Sentence Transformers defaults, optional hosted LLM keys, Discord, GitHub, and local artifact storage.
- `src/difflore/core/config.py`: Implemented `Settings` and cached `get_settings()` using `pydantic-settings` with `SecretStr` masking for credentials.
- `src/difflore/core/logging.py`: Implemented single-line JSON structured logging (`JsonFormatter`), `request_id_var` context propagation, and secret redaction (`redact_secrets`).
- `src/difflore/core/errors.py`: Implemented typed `DiffloreError` hierarchy (`NotFoundError`, `ConflictError`, `ValidationError`, `RateLimitError`, `ServiceUnavailableError`) and FastAPI exception handlers returning structured JSON envelopes with `request_id`.
- `src/difflore/core/redis_client.py`: Implemented Redis client factory, `check_redis_health`, `CacheStore`, owner-verified Lua-scripted `DistributedLock`, and fixed-window `RateLimiter`.
- `src/difflore/storage/base.py`, `src/difflore/storage/local.py`: Defined `ArtifactStorage` protocol and `LocalArtifactStorage` with canonical path containment checks preventing directory traversal and symlink escapes.
- `src/difflore/db/base.py`, `src/difflore/db/models.py`, `src/difflore/db/session.py`, `src/difflore/db/__init__.py`: Implemented SQLAlchemy 2.0 ORM models (`User`, `Workspace`, `WorkspaceMembership`, `Repository`, `Branch`, `Conversation`, `Message`, `IndexingJob`, `ToolExecution`, `AuditEvent`), session management, and `check_database_health`.
- `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako`, `migrations/versions/0001_initial_schema.py`: Configured Alembic and authored initial schema migration creating all 10 tables, foreign keys, unique constraints, and indexes.
- `src/difflore/worker/tasks.py`, `src/difflore/worker/queue.py`, `src/difflore/worker/main.py`, `src/difflore/worker/__init__.py`: Implemented `JobQueueService` (submit, get, list, retry, cancel), `execute_job` worker task (with distributed locking, attempt tracking, simulated-failure retry support, and artifact persistence), and RQ worker entrypoint.
- `src/difflore/api/main.py`, `src/difflore/api/deps.py`, `src/difflore/api/middleware.py`, `src/difflore/api/schemas.py`, `src/difflore/api/routes/health.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/routes/v1/jobs.py`, `src/difflore/api/__init__.py`: Implemented FastAPI app factory with `RequestIDMiddleware`, fixed-window rate-limit dependency, `/health`, `/ready` (PostgreSQL, Redis, Qdrant, artifact storage), `/api/v1/info`, and `/api/v1/jobs` lifecycle endpoints (`POST`, `GET`, `GET /{job_id}`, `POST /{job_id}/retry`, `POST /{job_id}/cancel`).
- `docker/Dockerfile.api`, `docker/Dockerfile.worker`, `docker-compose.yml`: Created non-root Dockerfiles for API (running `alembic upgrade head` before `uvicorn`) and RQ worker, plus single-command `docker-compose.yml` defining `postgres`, `redis`, `qdrant`, `api`, `worker`, and mounted `./artifacts` volume.
- `.github/workflows/ci.yml`: Added GitHub Actions CI workflow running `ruff check`, `ruff format --check`, `pytest tests/unit -v`, and `docker compose config -q` on pushes and pull requests without paid SaaS dependencies.
- `README.md`: Documented one-command `docker compose up --build` quickstart, local testing setup, and repository layout.
- `tests/conftest.py`, `tests/unit/test_config_and_logging.py`, `tests/unit/test_storage.py`, `tests/unit/test_redis_primitives.py`, `tests/unit/test_api_health_and_errors.py`, `tests/unit/test_jobs_unit.py`, `tests/integration/test_migrations_and_models.py`, `tests/e2e/test_job_lifecycle_e2e.py`: Added unit, integration, and e2e test suites covering config/logging, artifact storage, Redis primitives, health/readiness/error handlers, Alembic upgrade/downgrade + CRUD, and end-to-end job lifecycle.

### Verification Checks Run
- `.venv\Scripts\ruff.exe check src tests` -> `All checks passed!` (exit 0)
- `.venv\Scripts\ruff.exe format --check src tests` -> `42 files already formatted` (exit 0)
- `.venv\Scripts\pytest.exe tests -v` -> `23 passed, 1 warning in 3.97s` across unit, integration, and e2e tests (exit 0)
- `docker compose config -q` -> valid Compose configuration (exit 0)

### Assumptions & Tradeoffs
- ORM models use SQLAlchemy 2.0 portable types (`Uuid`, `JSON`, `DateTime(timezone=True)`) so unit, integration, and e2e tests can verify schema migrations and persistence against SQLite without requiring a live PostgreSQL server, while running against PostgreSQL (`psycopg` v3) in Docker Compose and when `TEST_DATABASE_URL` is set.
- `IndexingJob` includes an optional `job_type` (`"sample"` in Milestone 1) with nullable `workspace_id`/`repository_id`/`branch_id` so Milestone 1 sample background jobs can be submitted and verified via `/api/v1/jobs` before Milestone 2 repository ingestion endpoints are added.
- Unit and e2e tests use an in-memory `FakeRedis` and stubbed RQ queue in the local test suite so CI unit tests pass with zero external service dependencies; live Redis/PostgreSQL/Qdrant wiring is configured in `docker-compose.yml` and probed by `/ready`.

### Known Issues / Notes for Reviewer
- `docker compose config -q` passed, while live container startup (`docker compose up --build`) was not executed here because the Docker Desktop daemon is not running on the host (`docker info` reported pipe `dockerDesktopLinuxEngine` unavailable).
- Integration test `tests/integration/test_migrations_and_models.py` ran against SQLite by default; running it against a live PostgreSQL instance requires setting `TEST_DATABASE_URL`.


## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-19
- **Milestone:** M01-backend-foundation
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, and 3

### Completed Work
- `src/difflore/worker/queue.py`: Extracted `_enqueue_or_fail()` so `submit_job` and `retry_job` mark the persisted `IndexingJob` as `failed` (with redacted `error_message` and `completed_at`) if `self.queue.enqueue(...)` raises, keeping database state consistent with the queue and allowing subsequent `retry_job` calls. Also added a unique retry suffix on RQ job IDs to prevent collisions across repeated retries (Finding 1).
- `src/difflore/core/config.py`: Added `_empty_string_to_none` field validator on optional secret/string fields (`openai_api_key`, `anthropic_api_key`, `discord_bot_token`, `discord_application_id`, `github_token`, `github_webhook_secret`) so blank placeholders copied from `.env.example` normalize to `None` instead of `SecretStr('')` (Finding 3).
- `tests/integration/test_live_services_rq.py`: Added service-backed integration test (`test_live_postgres_and_rq_worker_roundtrip`) gated on `TEST_DATABASE_URL` and `TEST_REDIS_URL` exercising Alembic PostgreSQL migrations, real Redis/RQ enqueue + cancel, and real `rq.SimpleWorker(..., burst=True)` execution with artifact verification (Finding 2).
- `tests/unit/test_jobs_unit.py`: Added `test_enqueue_failure_marks_job_failed_and_allows_retry` verifying enqueue failures during both `submit_job` and `retry_job` mark the job `failed` and remain retryable (Finding 1).
- `tests/unit/test_config_and_logging.py`: Added `test_settings_empty_string_secrets_normalize_to_none` verifying blank secret/string environment values normalize to `None` (Finding 3).
- `README.md`: Documented running `tests/integration/test_live_services_rq.py` with `TEST_DATABASE_URL` and `TEST_REDIS_URL` against running PostgreSQL + Redis containers (Finding 2).

### Verification Checks Run
- `.venv\Scripts\ruff.exe check src tests` -> `All checks passed!` (exit 0)
- `.venv\Scripts\ruff.exe format --check src tests` -> `43 files already formatted` (exit 0)
- `.venv\Scripts\pytest.exe tests/unit -v` -> `23 passed, 1 warning in 2.91s` (exit 0)
- `.venv\Scripts\pytest.exe tests -v` -> `25 passed, 1 skipped, 1 warning in 4.89s` (`test_live_postgres_and_rq_worker_roundtrip` skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were unset) (exit 0)
- `docker compose config -q` -> valid Compose configuration (exit 0)

### Assumptions & Tradeoffs
- Used `rq.SimpleWorker(..., burst=True)` in `tests/integration/test_live_services_rq.py` instead of a forking `Worker` so the live-service integration test can run identically on both Windows and Linux hosts against Docker Compose PostgreSQL and Redis.

### Known Issues / Notes for Reviewer
- `test_live_postgres_and_rq_worker_roundtrip` was skipped in this local run because Docker Desktop daemon is not running on the host (`TEST_DATABASE_URL` and `TEST_REDIS_URL` unset); run it against `docker compose up -d postgres redis` when Docker is available.
