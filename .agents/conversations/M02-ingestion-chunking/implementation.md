# Milestone 2 Implementation Log

> Implementor-only file. Append `## Implementation Round <N>` below without altering prior rounds.

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M02-ingestion-chunking
- **Scope / Findings Addressed:** Initial milestone implementation for Milestone 2 (Repository ingestion and intelligent code chunking).

### Completed Work
- `pyproject.toml`: Added `tree-sitter` and language grammar packages (`tree-sitter-python`, `tree-sitter-javascript`, `tree-sitter-typescript`, `tree-sitter-json`, `tree-sitter-yaml`, `tree-sitter-markdown`) to project dependencies.
- `docker/Dockerfile.worker`: Added `git` package installation so the RQ worker container can clone repositories into isolated temporary workspaces.
- `src/difflore/core/config.py`: Added Milestone 2 ingestion configuration (`ingestion_max_file_size_bytes`, `ingestion_clone_timeout_seconds`, `ingestion_fallback_chunk_lines`, `ingestion_fallback_overlap_lines`).
- `src/difflore/db/models.py`: Added `progress_json` to `IndexingJob` and added `IndexedFile`, `CodeChunk`, and `IndexingProgressEvent` ORM models with unique constraints preventing duplicate chunks on re-indexing the same commit.
- `migrations/versions/0002_ingestion_and_chunks.py`: Added Alembic migration creating `indexed_files`, `code_chunks`, `indexing_progress_events`, and `indexing_jobs.progress_json`.
- `src/difflore/rag/filters.py`: Implemented ignore rules for generated files, lockfiles, vendored/build directories, secrets (`.env*` excluding templates, `*.pem`, `*.key`, etc.), binaries (extension + null-byte detection), and oversized files, plus language and test-file detection.
- `src/difflore/rag/git_workspace.py`: Implemented `IsolatedGitWorkspace` context manager for cloning repositories into temporary directories, pinning branch/commit SHA, listing tracked files, and computing `git diff --name-status` deltas.
- `src/difflore/rag/parsers.py`: Implemented Tree-sitter parser registry for Python, JavaScript, TypeScript, TSX, JSON, YAML, and Markdown with graceful fallback.
- `src/difflore/rag/chunker.py`: Implemented semantic chunking for Python, JS/TS/TSX (modules, classes, methods, functions, imports, parent/child links), Markdown (heading hierarchy), JSON/YAML (configs and OpenAPI/Swagger `api_spec`), test classification, and line-windowed text fallback preserving 1-indexed `start_line`/`end_line`.
- `src/difflore/rag/indexer.py`: Implemented `RepositoryIndexer` with incremental hash/commit diffing, full re-index support, duplicate-free idempotency, per-file failure isolation, progress event persistence, and `index_report.json` artifact output.
- `src/difflore/rag/cli.py`: Added CLI `index` and `reindex` commands (`python -m difflore.rag.cli`).
- `src/difflore/worker/tasks.py`: Extended `_run_job_handler` to dispatch `repo_index` and `repo_reindex` jobs to `RepositoryIndexer`.
- `src/difflore/api/schemas.py`, `src/difflore/api/routes/v1/repositories.py`, `src/difflore/api/routes/v1/jobs.py`, `src/difflore/api/routes/v1/router.py`: Added `POST /api/v1/repositories`, `POST /api/v1/repositories/{repository_id}/index`, `GET /api/v1/repositories/{repository_id}/indexing-status`, `GET /api/v1/repositories/{repository_id}/chunks`, and `GET /api/v1/jobs/{job_id}/events` (JSON and `?stream=true` SSE).
- `tests/unit/test_filters_and_chunker.py`, `tests/integration/test_repository_indexer.py`, `tests/e2e/test_repository_indexing_e2e.py`: Added unit, integration, and e2e tests covering filtering, Tree-sitter + fallback chunking, branch/commit pinning, incremental indexing, no-duplicate idempotency, per-file failure isolation, and API/worker/SSE lifecycle.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `56 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `29 passed, 1 warning in 0.69s` (exit 0)
- `.venv/bin/pytest tests -v` -> `34 passed, 1 skipped, 1 warning in 2.21s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)
- Alembic upgrade/metadata comparison/downgrade/upgrade script -> `DIFF_COUNT: 0`, `ALEMBIC_ROUNDTRIP_OK` (exit 0)

### Assumptions & Tradeoffs
- SQLite is used for unit/integration/e2e tests in the local suite; PostgreSQL DDL compatibility is preserved via standard SQLAlchemy types and Alembic `batch_alter_table`, though live PostgreSQL + Docker Compose runtime verification was not run in this session.
- `Git` cloning in `IsolatedGitWorkspace` uses `git` CLI with `core.hooksPath=/dev/null` and `protocol.file.allow=always` to support both remote URLs and local repository paths in tests without running repository hooks.

### Known Issues / Notes for Reviewer
- `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` was skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were not set.
- `docker compose up --build` was not executed in this session (Docker socket is not exposed inside the agent sandbox).

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M02-ingestion-chunking
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, 5, and 6.

### Completed Work
- `src/difflore/rag/indexer.py` (Finding 1, 2, 4, 5):
  - Skips symlinks (`abs_path.is_symlink()`) and verifies `abs_path.resolve(strict=True).is_relative_to(repo_root)` before reading any tracked file.
  - Scoped `IndexedFile` lookups and `_replace_file_chunks` deletions by `branch_id` so indexing a second branch never overwrites or deletes another branch's files/chunks, and kept `branch_id` + `commit_sha` consistent on unchanged files.
  - Wrapped per-file DB upsert/chunk replacement and per-file failure recording in `self.session.begin_nested()` savepoints so DB errors during persistence are isolated per file.
  - Passed `allow_local` (defaulting to `settings.ingestion_allow_local_clone`) into `IsolatedGitWorkspace`.
- `src/difflore/db/models.py`, `migrations/versions/0002_ingestion_and_chunks.py` (Finding 2):
  - Made `IndexedFile.branch_id` and `CodeChunk.branch_id` non-nullable (`ondelete="CASCADE"`) and updated unique constraints to `("repository_id", "branch_id", "file_path")` and `("repository_id", "branch_id", "commit_sha", "file_path", "chunk_index")`.
- `src/difflore/rag/chunker.py` (Finding 3):
  - Replaced discarded Markdown parse with `_chunk_markdown_tree` using the `tree-sitter-markdown` AST (`section`, `atx_heading`, `setext_heading`) and added fence-aware fallback `_chunk_markdown_fallback`, so `#` comments inside fenced code blocks do not split sections and setext headings are detected.
- `src/difflore/core/config.py`, `src/difflore/rag/git_workspace.py`, `src/difflore/api/routes/v1/repositories.py` (Finding 2, 4):
  - Added `ingestion_allow_local_clone: bool = False` in `Settings` and `validate_clone_url` in `git_workspace.py` (rejecting `-` option injection and local paths/file URLs unless `allow_local=True`); only passes `-c protocol.file.allow=always` when `allow_local=True`.
  - Validated `clone_url` in `POST /api/v1/repositories/{repository_id}/index` and added optional `branch` and `commit_sha` filters to `GET /api/v1/repositories/{repository_id}/chunks`.
- `README.md` (Finding 6):
  - Documented Milestone 2 repository registration, incremental/full indexing endpoints, indexing status/SSE progress events, chunk inspection endpoint, and `python -m difflore.rag.cli index|reindex` commands.
- `tests/unit/test_filters_and_chunker.py`, `tests/integration/test_repository_indexer.py`, `tests/e2e/test_repository_indexing_e2e.py`:
  - Added tests for fenced code blocks + setext headings in Markdown, `validate_clone_url`, tracked symlinks pointing outside the workspace, multi-branch indexing isolation, and savepoint isolation on DB chunk persistence errors.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `56 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `30 passed, 1 warning in 0.71s` (exit 0)
- `.venv/bin/pytest tests -v` -> `38 passed, 1 skipped, 1 warning in 2.21s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)
- Alembic `upgrade head` / `compare_metadata` / `downgrade base` / `upgrade head` script -> `DIFF_COUNT: 0`, `ALEMBIC_ROUNDTRIP_OK` (exit 0)

### Assumptions & Tradeoffs
- Local filesystem cloning (`file://` or bare paths) is disabled by default (`ingestion_allow_local_clone=False`) and enabled explicitly in tests via `allow_local=True` or `INGESTION_ALLOW_LOCAL_CLONE=true`.

### Known Issues / Notes for Reviewer
- `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` was skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were not set.
- `docker compose up --build` was not executed in this session (Docker socket is not exposed inside the agent sandbox).

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M02-ingestion-chunking
- **Scope / Findings Addressed:** Addresses Review Round 2 Finding 1 (Minor — Markdown section boundary overlap).

### Completed Work
- `src/difflore/rag/chunker.py`: Updated `_chunk_markdown_tree` to handle Tree-sitter `end_point.column == 0` and cap leaf sections by `next_sibling_row` so no Markdown section chunk includes the following heading line.
- `tests/unit/test_filters_and_chunker.py`: Added assertions in `test_chunk_markdown_headings_and_hierarchy` verifying that nested sections and preambles do not include the next section's heading line.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `56 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `30 passed, 1 warning in 0.70s` (exit 0)
- `.venv/bin/pytest tests -v` -> `38 passed, 1 skipped, 1 warning in 2.15s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.
