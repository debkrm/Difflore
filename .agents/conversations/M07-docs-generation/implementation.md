# Implementation Handoff — Milestone 7

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M07-docs-generation
- **Scope / Findings Addressed:** Initial milestone implementation for Milestone 7 (Documentation generation and `/docs`).

### Completed Work
- `.agents/conversations/M07-docs-generation/milestone.md`: Created milestone contract from `MILESTONES.md`.
- `src/difflore/docs/__init__.py`: Exported M7 discovery, validation, and service primitives.
- `src/difflore/docs/discovery.py`: Implemented `discover_repository_docs` for API route discovery (FastAPI/Python & JS/TS), Pydantic/dataclass/TS interface schema discovery, implementation-symbol-to-test-and-doc linking (`SymbolLink`), and missing/stale route, missing schema, and missing README section detection.
- `src/difflore/docs/validator.py`: Implemented `validate_docs_diff` combining `validate_unified_diff` with doc-only file scope enforcement, Markdown heading/fence/link checks, relative link warnings, and source citation enforcement (`require_citations`).
- `src/difflore/docs/service.py`: Implemented `DocsService.propose_docs` to run discovery + hybrid RAG retrieval, prompt the LLM with untrusted-data wrapping, validate the generated documentation diff, persist `docs/<request_id>/proposed.diff` and `discovery.json` artifacts, and create a pending `ActionApproval` compatible with the Milestone 6 `PrService.approve_and_execute` pipeline.
- `src/difflore/api/schemas.py`: Added `DocsProposeRequest` and `DocsProposeResponse`.
- `src/difflore/api/deps.py`: Added `get_docs_service` dependency provider.
- `src/difflore/api/routes/v1/docs.py`: Added `POST /api/v1/docs/propose`, `POST /api/v1/docs/{proposal_id}/approve`, and `GET /api/v1/docs/{proposal_id}` (reusing `PrService.approve_and_execute` and `PrService.get_proposal`).
- `src/difflore/api/routes/v1/router.py`: Registered `docs.router` on `v1_router`.
- `src/difflore/bot/discord_bot.py`: Added `build_docs_command_definition`, `format_discord_docs_reply`, command registration for `/docs`, and `handle_interaction` support for `/docs` with M6 approval buttons.
- `tests/unit/test_docs_discovery_and_validator.py`: Added unit tests for route/schema/symbol-link/staleness discovery and Markdown/diff validation.
- `tests/integration/test_docs_service.py`: Added integration tests for `DocsService.propose_docs`, M6 PR delivery via `PrService.approve_and_execute`, audit event recording, and rejection of code-modifying diffs.
- `tests/e2e/test_docs_api_e2e.py`: Added end-to-end API + Discord `/docs` proposal, approval, PR creation, status check, and base branch preservation test.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `88 passed, 1 skipped, 2 warnings in 12.77s` (exit 0; the 1 skipped test is the pre-existing live-service RQ integration test when external services are not running)

### Assumptions & Tradeoffs
- `/docs` proposals reuse the Milestone 6 `ActionApproval` model and `PrService.approve_and_execute` workflow directly so all approval gates, isolated git workspaces, test runs, branch creation, commits, PR creation, and audit logging share one verified path.
- `validate_docs_diff` restricts `/docs` proposals to documentation files (`.md`, `.mdx`, `.rst`, `.txt`, and `README*`/`CHANGELOG*`/`CONTRIBUTING*`/`USAGE*`/`API*` prefixes) to prevent unintended source code mutations during documentation tasks.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M07-docs-generation
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1–10.

### Completed Work
- `src/difflore/docs/discovery.py`:
  - **Finding 1:** Restricted `is_doc_file` to documentation extensions (`.md`, `.mdx`, `.rst`, `.txt`) and exact extensionless doc basenames (`readme`, `changelog`, `contributing`, `license`), rejecting `api.py`, `usage.py`, `readme.py`, etc.
  - **Finding 2:** Added `reconstruct_files_from_chunks` to place chunk lines at exact `start_line..end_line` positions (preserving blank lines and avoiding class/method duplication) and added optional `file_contents` override to `discover_repository_docs`.
  - **Finding 3:** Added `_resolve_router_mount_prefixes` to compose FastAPI `include_router(...)` mount prefixes across files.
  - **Finding 9:** Added `_DOC_TABLE_ROUTE_RE` and `_extract_doc_mentioned_routes` to parse Markdown endpoint table rows (`| METHOD | /path | ... |`) for stale-route detection.
- `src/difflore/rag/indexer.py`:
  - **Finding 2 & 3:** Persisted exact indexed file snapshots to `repos/<repo_id>/<branch_id>/files/<file_path>` in `ArtifactStorage` during repository indexing.
- `src/difflore/docs/service.py`:
  - **Finding 2:** Loaded exact file snapshots from `ArtifactStorage` (with `reconstruct_files_from_chunks` fallback) before discovery and diff validation.
  - **Finding 8:** Added `_validate_docs_target` to fail with `NotFoundError` and `missing_target` details when a specific target path/symbol/route/schema is not present in the indexed repository.
- `src/difflore/docs/validator.py`:
  - **Finding 6:** Extended `validate_docs_diff(..., require_citations=True)` to verify that every cited file path exists in `indexed_files` and any explicit `#L<line>` / `:<line>` range is within the file's line count.
- `src/difflore/api/routes/v1/docs.py`:
  - **Finding 7:** Added `_ensure_docs_proposal` to enforce `action_bundle_json["kind"] == "docs"` on `/api/v1/docs/{proposal_id}/approve` and `GET /api/v1/docs/{proposal_id}`, returning `404` for `/pr` proposals.
- `evals/fixtures/sample_py_service/` & `evals/datasets/m00_baseline_benchmark.json`:
  - **Finding 4:** Created the `M00-DOCS-001` benchmark fixture repository (`routes.py` with `APIRouter(prefix="/v1")` and `GET /v1/jobs/{job_id}`, `schemas.py` with `JobStatusResponse`, `tests/test_routes.py`, `pyproject.toml`, and `README.md` with endpoint table drift) and updated `M00-DOCS-001` `fixture_status` to `"ready"`.
- `README.md`:
  - **Finding 10:** Added the `Documentation Generation & /docs Workflow (Milestone 7)` section documenting API endpoints, Discord `/docs` command, approval buttons, and artifacts.
- `tests/unit/test_docs_discovery_and_validator.py`, `tests/integration/test_docs_service.py`, `tests/e2e/test_docs_api_e2e.py`:
  - **Findings 1–9:** Added unit, integration, and e2e tests covering `is_doc_file` rejection of `.py` files, multi-section README reconstruction, cross-file `include_router` prefixes, Markdown table stale routes, hallucinated citation rejection, `M00-DOCS-001` benchmark discovery/PR delivery, missing target `NotFoundError`, and `/docs` rejection of `/pr` proposal IDs; formatted all files with `ruff format`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `102 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `90 passed, 1 skipped, 2 warnings in 13.74s` (exit 0)

### Assumptions & Tradeoffs
- `RepositoryIndexer` writes indexed file snapshots to `ArtifactStorage` under `repos/<repo_id>/<branch_id>/files/<rel_path>` so `DocsService` can validate hunks and discover module-level router definitions against exact file contents without altering the existing `CodeChunk` schema or `chunk_file` behavior.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M07-docs-generation
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 3, 11, and 12.

### Completed Work
- `src/difflore/rag/indexer.py`:
  - **Finding 3:** Backfilled missing file snapshots (`repos/<repo_id>/<branch_id>/files/<rel_posix>`) in `ArtifactStorage` during the incremental unchanged-file skip path so pre-M7 indexed repositories receive exact snapshots on re-index.
- `src/difflore/rag/chunker.py`:
  - **Finding 3:** Emitted a `module` chunk in `_chunk_python` when a Python file contains `APIRouter` or `include_router`, ensuring `discover_repository_docs(chunks)` and `reconstruct_files_from_chunks(chunks)` preserve module-level router prefixes and mounts even without separate file snapshots.
- `src/difflore/docs/discovery.py`:
  - **Finding 11:** Updated `_PY_ROUTE_DECORATOR_RE` to match route decorators on any Python router variable (`@<ident>.get|post|put|patch|delete|options|head(...)`), capturing routes such as `@v1_router.get("/info")`.
- `src/difflore/docs/service.py`:
  - **Finding 12:** Updated `_validate_docs_target` with `_matches_file_target` so file targets only match exact paths, `/<target>` path boundaries, or exact basenames—rejecting bare fragments like `"py"`.
- `tests/unit/test_docs_discovery_and_validator.py`:
  - **Findings 3 & 11:** Added `test_discover_mounted_routes_from_real_chunk_file_output_and_custom_router_name` verifying mounted `/api/v1/info` and `/api/v1/items` discovery directly from `chunk_file` output (no `file_contents`) and custom router variable names.
- `tests/integration/test_docs_service.py`:
  - **Finding 12:** Verified bare fragment target `"py"` is rejected with `NotFoundError`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `102 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `91 passed, 1 skipped, 2 warnings in 13.87s` (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.
