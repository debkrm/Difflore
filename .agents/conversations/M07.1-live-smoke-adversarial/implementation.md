# Implementation Handoff — Milestone 7.1

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Fixes all 4 real-world issues uncovered during live Docker Compose + Ollama (`qwen2.5-coder:3b`) + Qdrant smoke testing.

### Completed Work
- `docker-compose.yml`: Added `extra_hosts: ["host.docker.internal:host-gateway"]` to `api` and `worker` services so Linux containers resolve `host.docker.internal` to the host Ollama daemon.
- `src/difflore/core/config.py` & `.env.example`: Increased default `llm_request_timeout_seconds` from `60.0` to `120.0` and documented `LLM_REQUEST_TIMEOUT_SECONDS=120.0` in `.env.example`.
- `src/difflore/docs/service.py`: Compacted the `discovery_prompt_summary` sent to the LLM in `DocsService.propose_docs` (capping `routes`, `schemas`, `symbol_links`, `existing_doc_files`, `missing_routes`, `stale_routes`, `missing_schemas`) while preserving the full `discovery.json` artifact and API response.
- `src/difflore/agent/orchestrator.py`: Seeded `ReadOnlyAgentOrchestrator.run` with an initial bounded hybrid retrieval pass (`top_k=4`, `char_budget<=4000`) wrapped in `<untrusted_repository_data source="initial_retrieval">` and populated `seen_citations` / `state.retrieved_context`, ensuring prose-only responses from small local models remain grounded with verified citations.
- `src/difflore/tools/fix_tools.py`: Added `_is_runnable_test_file` to exclude non-test boilerplate (`__init__.py`, `conftest.py`, `.gitkeep`, and non-code extensions) from `_collect_test_files`.
- `tests/unit/test_m071_smoke_fixes.py`: Added unit tests covering the `120.0s` default LLM timeout, exclusion of `__init__.py`/`conftest.py`/`.gitkeep` in `run_discover_tests`, and `ReadOnlyAgentOrchestrator` initial retrieval seeding for prose-only models.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `94 passed, 1 skipped, 2 warnings in 14.22s` (exit 0; skipped test is `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset)

### Assumptions & Tradeoffs
- Initial retrieval seeding in `ReadOnlyAgentOrchestrator.run` is bounded (`top_k=4`, max `4000` chars) and fails open (caught exception) so unit tests without Qdrant or `retrieval_service` continue to run normally.

### Known Issues / Notes for Reviewer
- Local `.env` (gitignored) was updated with `LLM_REQUEST_TIMEOUT_SECONDS=180.0` for live CPU testing; `.env.example` remains placeholder-only with `LLM_REQUEST_TIMEOUT_SECONDS=120.0`.
- Rebuilding/restarting the live Docker Compose `api` and `worker` containers is required before re-running live HTTP smoke tests against `http://localhost:8000`.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, and 3.

### Completed Work
- `tests/unit/test_m071_smoke_fixes.py`:
  - **Finding 1:** Added `test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact` with 45 routes and 45 `symbol_links`, verifying the LLM prompt receives capped lists (`40` routes, `20` `symbol_links`), total counts, and `"truncated": true` while `proposal.discovery` and `docs/req-compact-1/discovery.json` preserve all 45 entries.
- `src/difflore/agent/orchestrator.py`:
  - **Finding 2:** Added `logger.warning(...)` with `request_id` and `exc_info=True` when initial retrieval seeding fails, preserving fail-open behavior while making failures diagnosable.
- `src/difflore/docs/service.py`:
  - **Finding 3:** Added `routes_total`, `schemas_total`, `symbol_links_total`, `missing_routes_total`, `stale_routes_total`, `missing_schemas_total`, and `truncated` flag to `discovery_prompt_summary` so the LLM knows when the summary is partial.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `95 passed, 1 skipped, 2 warnings in 14.74s` (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.
