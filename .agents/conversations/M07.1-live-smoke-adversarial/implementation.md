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

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 3 Finding 1 (live `/docs/propose` timeout on CPU with `qwen2.5-coder:3b`).

### Completed Work
- `src/difflore/docs/service.py`:
  - Tightened `discovery_prompt_summary` caps (`routes[:15]`, `schemas[:10]` with `{name, kind, file_path}` only, `symbol_links[:10]`, `existing_doc_files[:10]` with `{file_path, headings[:6]}` only, `missing_routes[:15]`, `stale_routes[:15]`, `missing_schemas[:15]`) and serialized with compact JSON (`separators=(",", ":")`) instead of `indent=2`.
  - Reduced `/docs` retrieval budget (`top_k=4`, `char_budget=min(retrieval_context_char_budget, 3500)`) and LLM `max_tokens=900` so total prompt + decode fits comfortably inside `qwen2.5-coder:3b`'s `4096` context window and completes within the timeout on CPU.
- `tests/unit/test_m071_smoke_fixes.py`:
  - Updated `test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact` assertions to match the tightened caps (`15` routes, `10` `symbol_links`) while still asserting `routes_total=45`, `symbol_links_total=45`, `truncated=True`, and full 45-entry preservation in `proposal.discovery` and `docs/req-compact-1/discovery.json`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `95 passed, 1 skipped, 2 warnings in 13.96s` (exit 0)
- Live Ollama benchmark (`OllamaLLMAdapter` -> `http://127.0.0.1:11434`, `qwen2.5-coder:3b`, `max_tokens=900`) on compacted `/docs` prompt (`5932` chars) -> `elapsed=105.10s prompt_tokens=1649 completion_tokens=692 content_len=2187` (exit 0)

### Assumptions & Tradeoffs
- Note for live Docker verification: the running `api` container must be rebuilt/restarted (`docker compose --profile bot up --build -d api`) to pick up the updated `src/difflore/docs/service.py` before re-running `POST /api/v1/docs/propose` against `http://localhost:8000`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 4 Finding 1 (live `/docs/propose` HTTP 422 from small local models failing to emit raw JSON `unified_diff` + default timeout < 137s).

### Completed Work
- `src/difflore/core/config.py` & `.env.example`:
  - Raised default `llm_request_timeout_seconds` to `180.0` so CPU-bound local Ollama calls do not time out under default settings.
- `src/difflore/docs/service.py`:
  - Tightened `discovery_prompt_summary` (`routes[:8]`, `schemas[:5]`, `symbol_links[:5]`, `existing_doc_files[:5]`, `missing_routes[:8]`, `stale_routes[:8]`, `missing_schemas[:8]`), retrieval (`top_k=3`, `char_budget<=2000`), and `max_tokens=450` to cut CPU inference latency.
  - Added `_resolve_target_doc_path` and `_build_append_markdown_diff` (using `difflib.unified_diff`) so when a small model returns `append_markdown` (or fenced `diff` / markdown text) instead of a hand-crafted `unified_diff`, `DocsService` deterministically builds an exact, hunk-aligned unified diff with verified `Sources:` citations from retrieved chunks.
- `tests/unit/test_m071_smoke_fixes.py`:
  - Updated default timeout and cap assertions (`180.0`, `8` routes, `5` `symbol_links`).
  - Added `test_docs_service_append_markdown_fallback_builds_valid_diff` verifying `append_markdown` produces a validated `awaiting_approval` proposal with grounded citations.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `96 passed, 1 skipped, 2 warnings in 14.16s` (exit 0)
- Live Ollama `append_markdown` + `validate_docs_diff` check (`http://127.0.0.1:11434`, `qwen2.5-coder:3b`, `max_tokens=450`) -> `elapsed=10.28s valid=True errors=[] diff_len=584` (exit 0)

### Assumptions & Tradeoffs
- Asking small local models for `append_markdown` (and computing the unified diff via `difflib.unified_diff`) eliminates fragile line-number math and JSON-escaping errors while remaining 100% backwards-compatible with models that emit `unified_diff` directly.
- Rebuild the `api` container (`docker compose --profile bot up --build -d api`) before running the live `POST /api/v1/docs/propose` check against `http://localhost:8000`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 5

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Completes live `POST /api/v1/docs/propose` verification against rebuilt `api` container with `qwen2.5-coder:3b`.

### Completed Work
- `src/difflore/docs/service.py`:
  - Auto-closed unbalanced fenced code blocks in `_build_append_markdown_diff`.
  - Added explicit `Verified Source Paths` list in the `/docs` user prompt and set `max_tokens=600` to prevent mid-block truncation and path abbreviations on small local models.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `96 passed, 1 skipped, 2 warnings in 14.52s` (exit 0)
- Live `POST /api/v1/docs/propose` (`{"target": "README.md", "repository": "debkrm/Difflore"}` against `http://localhost:8000`) -> `status= awaiting_approval proposal_id= f9574ade-4536-4564-bf5e-0a7ea25964fa touched= ['README.md'] error= None` (duration `1m54s`, exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 6

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 6 Findings 1, 2, and 3.

### Completed Work
- `src/difflore/docs/service.py`:
  - **Finding 1:** Removed raw unparsed `llm_resp.content` fallback and fence auto-close so truncated/malformed JSON and unbalanced fences are rejected with `ValidationError` instead of appending raw JSON to `README.md`.
  - **Finding 1:** Added `_sanitize_unverified_citations` to strip non-indexed file path references from `append_markdown` and always append missing verified `Sources:` citations from retrieved chunks.
  - **Finding 1:** Simplified the `/docs` prompt to request only 2 JSON fields (`append_markdown`, `summary`, `max_tokens=700`, `<= 12 lines`, no code fences) so small local models finish cleanly without mid-JSON truncation.
- `src/difflore/core/config.py` & `.env.example`:
  - **Finding 2:** Restored default `llm_request_timeout_seconds` to `120.0` (`LLM_REQUEST_TIMEOUT_SECONDS=120.0`) as specified in `milestone.md`.
- `tests/unit/test_m071_smoke_fixes.py`:
  - **Finding 2 & 3:** Restored `test_default_llm_timeout_is_120_seconds` and added `test_docs_service_rejects_malformed_json_and_unbalanced_fences_and_sanitizes_citations` covering truncated/malformed JSON, unbalanced fenced code blocks, and non-indexed citation sanitization + verified `Sources:` attachment.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `97 passed, 1 skipped, 2 warnings in 13.99s` (exit 0)

### Assumptions & Tradeoffs
- Rebuild the running `api` container (`docker compose --profile bot up --build -d api`) before running the live `POST /api/v1/docs/propose` check against `http://localhost:8000`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 7

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 7 Findings 1 and 2.

### Completed Work
- `src/difflore/docs/service.py`:
  - **Finding 1:** Replaced regex-only `_parse_docs_json` with `json.JSONDecoder().raw_decode` scanning so JSON containing nested `{...}` route templates (e.g. `/v1/jobs/{job_id}`) or wrapped in prose parses reliably.
  - **Finding 1:** Added `_build_deterministic_grounded_markdown` so when a small local model fails to emit valid JSON, `DocsService` builds clean, grounded Markdown from `discovery` (`missing_routes`, `stale_routes`, `missing_schemas`, `missing_sections`) and verified `citations`—never appending raw unparsed model text.
  - **Finding 2:** Reduced `discovery_prompt_summary` caps (`routes[:5]`, `schemas[:3]`, `symbol_links[:3]`, `existing_doc_files[:3]`, `missing_routes[:5]`, `stale_routes[:5]`, `missing_schemas[:5]`), retrieval budget (`top_k=2`, `char_budget<=1000`), and `max_tokens=300` so live `/docs/propose` completes well under the `120.0s` default timeout on CPU.
- `tests/unit/test_m071_smoke_fixes.py`:
  - Updated cap assertions (`5` routes, `3` `symbol_links`) and added `test_parse_docs_json_handles_nested_braces_in_route_paths`, plus tests for empty LLM output (`ValidationError`) and malformed-JSON deterministic grounded fallback (never raw JSON).

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `98 passed, 1 skipped, 2 warnings in 14.22s` (exit 0)
- Live Ollama `/docs` prompt + diff validation (`http://127.0.0.1:11434`, `qwen2.5-coder:3b`, `timeout=120.0`, `max_tokens=300`, `prompt_chars=3049`) -> `elapsed=42.80s prompt_tokens=828 completion_tokens=300 valid=True errors=[]` (exit 0)

### Assumptions & Tradeoffs
- Rebuild the running `api` container (`docker compose --profile bot up --build -d api`) before running the live `POST /api/v1/docs/propose` check against `http://localhost:8000`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 8

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-27
- **Milestone:** M07.1-live-smoke-adversarial
- **Scope / Findings Addressed:** Addresses Review Round 8 Finding 1 (`citations: []` and missing `Sources:` in live `/docs/propose`, plus target-doc self-citation check).

### Completed Work
- `src/difflore/rag/retrieval.py`:
  - Updated `assemble_context` so when `parts` is empty and `char_budget >= 200`, the first top-ranked chunk is trimmed to fit `char_budget` instead of being dropped—ensuring `context_text` and `citations` are preserved under tight budgets.
- `src/difflore/docs/service.py`:
  - Raised `/docs` retrieval budget to `top_k=3`, `char_budget=min(retrieval_context_char_budget, 1500)`.
- `src/difflore/docs/validator.py`:
  - Updated `validate_docs_diff(..., require_citations=True)` so citations referencing only the edited target document (`base.touched_files`) do not satisfy the source-citation requirement; at least one non-target source file citation (or `Sources:`/`References:`) is required.
- `tests/unit/test_docs_discovery_and_validator.py` & `tests/unit/test_m071_smoke_fixes.py`:
  - Updated `test_reconstruct_multi_section_readme_preserves_blank_lines_for_validation` to cite a source file (`src/app.py#L1`).
  - Added `test_assemble_context_trims_oversized_first_chunk_to_preserve_citations` and `test_validate_docs_diff_does_not_accept_target_doc_as_only_citation`.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `100 passed, 1 skipped, 2 warnings in 14.11s` (exit 0)

### Assumptions & Tradeoffs
- Rebuild the running `api` container (`docker compose --profile bot up --build -d api`) before running the live `POST /api/v1/docs/propose` check against `http://localhost:8000`.

### Known Issues / Notes for Reviewer
- None.
