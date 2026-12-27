# Milestone 7.1 Review Log

> Reviewer-only file. Append `## Review Round 1` below after independently verifying `implementation.md` and Milestone 7.1 deliverables.

## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work item — `extra_hosts: ["host.docker.internal:host-gateway"]` on `api` and `worker` in `docker-compose.yml`: PASS — `docker compose config` shows `host.docker.internal=host-gateway` under `api` (line 47) and `worker` (line 194); `docker compose config -q` exit 0.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and `LLM_REQUEST_TIMEOUT_SECONDS` documented in `.env.example`: PASS — `src/difflore/core/config.py:49` default is `120.0`; `.env.example:26` has `LLM_REQUEST_TIMEOUT_SECONDS=120.0`; the value flows into all three LLM adapters (`src/difflore/agent/llm.py:386,394,402`).
- Work item — Compact the discovery payload sent to the LLM in `DocsService.propose_docs` while preserving full `discovery.json` artifact and API response: PASS — `src/difflore/docs/service.py:239-249` builds a capped `discovery_prompt_summary`; the prompt uses it at line 289; `discovery_dict` is still written to `docs/{request_id}/discovery.json` (line 318) and returned in `DocsProposalResult.discovery` (line 398).
- Work item — Seed `ReadOnlyAgentOrchestrator.run` with bounded hybrid retrieval wrapped in `<untrusted_repository_data>` when `retrieval_service` is present: PASS — `src/difflore/agent/orchestrator.py:205-233` searches with `mode="hybrid"`, `top_k=4`, `char_budget<=4000`, fills `seen_citations`/`state.retrieved_context`, and embeds the context with `wrap_untrusted_data("initial_retrieval", ...)`.
- Work item — Exclude non-test helper/boilerplate files from `_collect_test_files`: PASS — `src/difflore/tools/fix_tools.py:17-29,43,55` adds `_is_runnable_test_file`, excluding `__init__.py`, `conftest.py`, `.gitkeep`, and non-code extensions for both filesystem and DB paths.
- Work item — Add unit tests covering each fix and re-run lint, format, Compose validation, and pytest: FAIL — `tests/unit/test_m071_smoke_fixes.py` has 3 tests covering timeout default, `_collect_test_files` exclusions, and orchestrator seeding. No test covers the `/docs` prompt-compaction fix (no test asserts the compacted prompt or `Discovery Summary`). See Finding 1.
- Exit criterion — `docker compose config -q` passes with `extra_hosts` configured: PASS — exit 0; `extra_hosts` present for both services.
- Exit criterion — `/docs` prompt uses a compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified at `service.py:239-249,289` and `config.py:49`; runtime behavior beyond unit/integration tests was not exercised against live Ollama.
- Exit criterion — `/ask` seeds initial grounded retrieval context and citations when `retrieval_service` is present without breaking existing ReAct tool-call tests: PASS — new test passes; full suite passes.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS — new unit test asserts `["tests/test_health.py"]`.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS — commands run below exited 0.
- Scope / safety guardrails: PASS — no new surfaces, no secrets committed, `.env.example` remains placeholder-only, retrieved context and repository files are wrapped as untrusted data.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `docker compose config | grep -n -A4 extra_hosts` -> two blocks, lines 46-47 (`api`) and 193-194 (`worker`), `- host.docker.internal=host-gateway`
- `.venv/bin/pytest -q` -> `94 passed, 1 skipped, 2 warnings in 11.41s` (exit 0); skipped test is the pre-existing live-service RQ test
- `.venv/bin/pytest -q tests/unit/test_m071_smoke_fixes.py` -> `3 passed in 0.69s` (exit 0)
- `git status --short` -> modified `.env.example`, `docker-compose.yml`, `src/difflore/agent/orchestrator.py`, `src/difflore/core/config.py`, `src/difflore/docs/service.py`, `src/difflore/tools/fix_tools.py`; untracked `.agents/conversations/M07.1-live-smoke-adversarial/`, `tests/unit/test_m071_smoke_fixes.py`
- `grep -rn "Discovery Summary\|discovery_prompt_summary\|symbol_links" tests/ --include=*.py` -> only `tests/unit/test_docs_discovery_and_validator.py:118` (discovery object, not prompt); no test asserts the compacted docs prompt
- Live Docker Compose + Ollama re-test not performed in this review (only static config and offline tests run).

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: tests/unit/test_m071_smoke_fixes.py:1-99; src/difflore/docs/service.py:239-249

The milestone work item requires unit tests covering each fix, but the `/docs` discovery-prompt compaction fix has no test. The new test file has only 3 tests (timeout default, `_collect_test_files` exclusion, orchestrator seeding). Nothing asserts that `DocsService.propose_docs` sends the capped `discovery_prompt_summary` to the LLM, that oversized discovery lists are bounded in the prompt, or that the full `discovery` dict is still present in the result and `discovery.json` artifact. A future change could reintroduce the full-discovery prompt overflow without failing CI.

Expected:
- Add a unit or integration test using a fake/stub retrieval service and an adapter that captures the prompt, with a discovery report larger than the caps (e.g., >40 routes or >20 `symbol_links`), and assert:
  - the LLM user prompt contains only the capped entry counts and `Discovery Summary`;
  - `proposal.discovery` and `docs/{request_id}/discovery.json` still contain the full uncapped lists.

Evidence:
- `tests/unit/test_m071_smoke_fixes.py` defines only `test_default_llm_timeout_is_120_seconds`, `test_discover_tests_excludes_init_conftest_and_gitkeep`, and `test_orchestrator_seeds_initial_retrieval_for_prose_only_models`.
- `.venv/bin/pytest -q tests/unit/test_m071_smoke_fixes.py` -> `3 passed`.
- `grep -rn "Discovery Summary\|discovery_prompt_summary" tests/ --include=*.py` -> no matches.
- `src/difflore/docs/service.py:239-249` defines the caps (`routes[:40]`, `schemas[:30]`, `symbol_links[:20]`, etc.); no test exercises them.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/agent/orchestrator.py:205-233

The initial retrieval seeding wraps the whole search block in `except Exception: pass` with no logging. If the embedding provider, Qdrant, or filter construction fails at runtime, `/ask` silently falls back to ungrounded mode and returns `citations: []`, which makes the exact live failure this milestone targets hard to diagnose from logs.

Expected:
- Keep the fail-open behavior (so tests and `/ask` still run), but log the failure with `logger.warning`/`logger.debug` and the exception context, or record a status/observation for the missing initial retrieval.

Evidence:
- `src/difflore/agent/orchestrator.py:230-232`: `except Exception:  # noqa: BLE001` followed by `pass`; no `logging` import or log call in the module.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/docs/service.py:239-249

The compacted discovery summary silently slices every list (`[:40]`, `[:30]`, `[:20]`) and gives the model no signal that entries were dropped or how many exist in total. On repositories that exceed the caps, the LLM can reasonably conclude the listed subset is complete and generate docs that omit routes/schemas. The actual counts exist later in `action_bundle["discovery_summary"]` but are not put in the prompt.

Expected:
- Include total counts or a truncation indicator in the prompt (for example, `routes_total`, `routes_truncated`, or an explicit `"truncated": true`), so the model knows the summary is partial.

Evidence:
- `src/difflore/docs/service.py:239-249` slices lists with no metadata about original lengths; the prompt at line 289 serializes only `discovery_prompt_summary` plus retrieved context.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work item — `extra_hosts: ["host.docker.internal:host-gateway"]` on `api` and `worker` in `docker-compose.yml`: PASS — unchanged from Round 1; `docker compose config -q` exit 0.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and `LLM_REQUEST_TIMEOUT_SECONDS` documented in `.env.example`: PASS — unchanged from Round 1 (`src/difflore/core/config.py:49`, `.env.example:26`).
- Work item — Compact the discovery payload sent to the LLM in `DocsService.propose_docs` while preserving full `discovery.json` artifact and API response: PASS — `src/difflore/docs/service.py:239-265` builds the capped summary with totals and a `truncated` flag; the prompt uses it at line 306; the full `discovery_dict` is still written to `docs/{request_id}/discovery.json` and returned in `DocsProposalResult.discovery`.
- Work item — Seed `ReadOnlyAgentOrchestrator.run` with bounded hybrid retrieval wrapped in `<untrusted_repository_data>` when `retrieval_service` is present: PASS — `src/difflore/agent/orchestrator.py:208-241` implements the seeding and now logs failures with `logger.warning(..., extra={"request_id": ctx.request_id}, exc_info=True)` at lines 236-240 while staying fail-open.
- Work item — Exclude non-test helper/boilerplate files from `_collect_test_files`: PASS — unchanged from Round 1 (`src/difflore/tools/fix_tools.py:17-29,43,55`).
- Work item — Add unit tests covering each fix and re-run lint, format, Compose validation, and pytest: PASS — `tests/unit/test_m071_smoke_fixes.py` now has 4 tests, including `test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact` with 45 routes and 45 `symbol_links`; it asserts capped prompt lists (40 routes, 20 symbol links), totals, `truncated: true`, and full discovery in both the result and `docs/req-compact-1/discovery.json`.
- Exit criterion — `docker compose config -q` passes with `extra_hosts` configured: PASS — exit 0.
- Exit criterion — `/docs` prompt uses a compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified at `service.py:239-265,306` and `config.py:49`; covered by the new test.
- Exit criterion — `/ask` seeds initial grounded retrieval context and citations when `retrieval_service` is present without breaking existing ReAct tool-call tests: PASS — new seeding test and full suite pass.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS — unit test asserts `["tests/test_health.py"]`.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS — commands run below exited 0.
- Scope / safety guardrails: PASS — no new surfaces, no secrets committed, `.env.example` is placeholder-only, retrieved repository data stays wrapped as untrusted data.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/pytest -q` -> `95 passed, 1 skipped, 2 warnings in 10.83s` (exit 0); skipped test is the pre-existing live-service RQ test
- `git status --short` -> modified `.env.example`, `docker-compose.yml`, `src/difflore/agent/orchestrator.py`, `src/difflore/core/config.py`, `src/difflore/docs/service.py`, `src/difflore/tools/fix_tools.py`; untracked `.agents/conversations/M07.1-live-smoke-adversarial/`, `tests/unit/test_m071_smoke_fixes.py`
- Live Docker Compose + Ollama re-test not performed in this review (only static config and offline tests run).

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact` in `tests/unit/test_m071_smoke_fixes.py:105-295` captures the LLM prompt, asserts `routes` length 40 with `routes_total` 45, `symbol_links` length 20 with `symbol_links_total` 45, `truncated is True`, and asserts 45 routes and 45 symbol links in `proposal.discovery` and `docs/req-compact-1/discovery.json`.
- Finding 2 (from Round 1): Resolved — `src/difflore/agent/orchestrator.py:236-240` logs `logger.warning("Initial retrieval seeding failed; continuing without seeded context", extra={"request_id": ctx.request_id}, exc_info=True)` instead of a silent `pass`; `JsonFormatter` (`src/difflore/core/logging.py:62-80`) renders the extra `request_id` and exception.
- Finding 3 (from Round 1): Resolved — `src/difflore/docs/service.py:239-265` adds `routes_total`, `schemas_total`, `symbol_links_total`, `missing_routes_total`, `stale_routes_total`, `missing_schemas_total`, and `truncated` to `discovery_prompt_summary`, and the new test asserts totals and `truncated: true`.

### Findings

No open findings.

## Review Round 3

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 2 (re-checked with live Docker Compose + Ollama smoke results)
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — rebuilt `api` container reached `http://host.docker.internal:11434/api/tags` with HTTP 200; in-container settings report `OLLAMA_BASE_URL=http://host.docker.internal:11434`.
- Goal item 2 — Ollama CPU timeout and oversized `/docs` discovery prompt: FAIL — live `POST /api/v1/docs/propose` for indexed repository `debkrm/Difflore` returned HTTP 503 after 184064 ms with the local 180s timeout; no docs proposal was saved. See Finding 1.
- Goal item 3 — `/ask` grounding for small local models: PASS — live `POST /api/v1/ask` request `4b3bf24ef03c4e4d9acc90203a2b6f61` returned `status: completed`, `confidence: medium`, 2 citations to `src/difflore/api/routes/health.py` and `src/difflore/storage/base.py`, with `tool_calls: []`.
- Goal item 4 — `/fix` non-test boilerplate excluded from test discovery: PASS — live `POST /api/v1/fix` request `4cf5ae2077214e73ae3f7183d56b9ddd` returned `selected_tests` containing only real test files (`evals/fixtures/sample_py_service/tests/test_routes.py`, `tests/e2e/test_ask_api_e2e.py`, `tests/e2e/test_docs_api_e2e.py`), with no `__init__.py` or `conftest.py`.
- Offline checks from Round 2: PASS — `ruff check`, `ruff format --check`, `docker compose config -q`, and `pytest -q` (95 passed, 1 skipped) all exited 0 at that time.
- Indexing and embeddings sync: PASS — `POST /api/v1/repositories/{id}/index` job `aeee6905-fa26-472c-9f29-c029ce406c02` succeeded in 4.4s; `POST /api/v1/repositories/{id}/embeddings/sync` returned `synced_chunks: 1153`.
- Scope / safety guardrails: PASS — no new surfaces or committed secrets; no files changed in this round.

### Independent Verification Runs
- `curl -sS --max-time 5 http://localhost:11434/api/tags` -> HTTP 200, model `qwen2.5-coder:3b`
- `curl -sS --max-time 120 http://localhost:11434/api/generate ...` -> `response: "OK"`
- `docker compose exec -T api python -c "... get_settings() ..."` -> `api TIMEOUT= 180.0 OLLAMA= http://host.docker.internal:11434 MODEL= qwen2.5-coder:3b`; worker `TIMEOUT= 180.0`
- `curl -sS --max-time 5 http://localhost:8000/ready` -> `{"status":"ready", ...}` with database, redis, qdrant, and artifact_storage all `ok`
- Live `/ask` (reviewer run and user run) -> HTTP 200, `completed`, `confidence: medium`, 2 citations, `tool_calls: []`
- Live `/fix` (user run) -> HTTP 200, `status: diagnosed`, `selected_tests` excludes boilerplate
- Live `/docs/propose` (user run, request `0122220cab4a47ebb0059225c48ae422`) -> HTTP 503 after 184064 ms; `docker compose logs api` shows request completed at `2026-12-27T15:28:07.053231+00:00` with `status_code: 503`; no Ollama `/api/chat` completion was logged for this request before the timeout
- `docker compose exec -T postgres ... "select id, status from action_approvals"` -> `(0 rows)`; no docs proposal created
- `docker compose exec -T postgres ... "select job_type, status from indexing_jobs"` -> `repo_reindex | succeeded` (job finished before the `/docs` request, so CPU contention from indexing did not cause the timeout)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — prompt compaction is now covered by `test_docs_service_compacts_prompt_but_preserves_full_discovery_artifact`.
- Finding 2 (from Round 1): Resolved — initial retrieval failures are logged with `logger.warning` and `exc_info=True`.
- Finding 3 (from Round 1): Resolved — `discovery_prompt_summary` now has totals and a `truncated` flag.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:239-308; src/difflore/agent/llm.py:92-115

The live `/docs/propose` smoke test still fails with HTTP 503 because the Ollama chat call exceeds the 180s timeout. The Round 2 approval was based on offline checks only; this round adds live evidence. After prompt compaction, the docs prompt still contains the capped discovery JSON plus retrieved context up to `12000` characters (`char_budget=min(retrieval_context_char_budget, 12000)` at `docs/service.py:271-277`) and requests up to `1800` tokens (`max_tokens=1800` at `docs/service.py:310`). On CPU with `qwen2.5-coder:3b`, the request did not complete in 184 seconds and produced no proposal. The milestone goal targets this exact failure (`/api/v1/docs/propose` timing out on CPU and the oversized prompt), so goal item 2 is not met end-to-end.

Expected:
- `/api/v1/docs/propose` must complete within the configured timeout on the target local stack (or the implementation must bound prompt and generation work so it fits the local model and timeout).
- Re-run the live `/docs/propose` smoke test against `debkrm/Difflore` and confirm a proposal is returned and `docs/{request_id}/discovery.json` is written.

Evidence:
- API log: `request_id: 0122220cab4a47ebb0059225c48ae422`, `POST /api/v1/docs/propose`, `status_code: 503`, `duration_ms: 184064`, completed at `2026-12-27T15:28:07.053231+00:00`.
- The only Ollama calls logged in that window are `/api/chat` for `/ask` (`4b3bf24e...`) and `/fix` (`4cf5ae20...`); no `/api/chat` completion for `0122220c...` exists, and `src/difflore/agent/llm.py:108-115` raises `ServiceUnavailableError` (HTTP 503) on `httpx.HTTPError` including the 180s read timeout.
- The indexing job `aeee6905-fa26-472c-9f29-c029ce406c02` had already succeeded at `15:21:20`, so the timeout is not from indexing load.
- No `action_approvals` rows exist after the request.

## Observation (outside M07.1 gate)

- The live `/fix` response returned `bug_category: assertion_test_failure` with `diagnosis_confidence: high`, but its `root_cause` refers to `_validate_dimensions` in `embeddings.py` and vector lengths 12 vs 10, which are unrelated to the supplied error (`AssertionError: expected 200, got 503 on GET /ready`). This is a small-model diagnosis quality issue in the M05 `/fix` path, not a M07.1 work item.

## Review Round 4

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged; `api` container reaches Ollama at `http://host.docker.internal:11434`.
- Goal item 2 — Ollama CPU timeout and oversized `/docs` discovery prompt: FAIL — live `POST /api/v1/docs/propose` for `debkrm/Difflore` no longer timed out, but returned HTTP 422 after 137307 ms because the model output did not produce a valid `unified_diff`; no proposal, no artifacts, and no `action_approvals` row. See Finding 1.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged from Round 3.
- Goal item 4 — `/fix` non-test boilerplate excluded from test discovery: PASS — unchanged from Round 3.
- Work item — Compact the discovery payload sent to the LLM in `DocsService.propose_docs` while preserving full `discovery.json` artifact and API response: PASS — `src/difflore/docs/service.py:239-271` now uses tighter caps (`routes[:15]`, `schemas[:10]` with `{name, kind, file_path}`, `symbol_links[:10]`, `existing_doc_files[:10]` with `file_path` and `headings[:6]`, `missing_routes[:15]`, `stale_routes[:15]`, `missing_schemas[:15]`) and compact JSON at line 313; `discovery_dict` is still written to `docs/{request_id}/discovery.json` at lines 337-340 when validation passes.
- Exit criterion — `/docs` prompt uses a compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified at `src/difflore/docs/service.py:239-319`; the live call respected the configured 180s timeout (HTTP 200 from Ollama after ~134s).
- Exit criterion — `/ask` seeds initial grounded retrieval context and citations when `retrieval_service` is present without breaking existing ReAct tool-call tests: PASS — full suite passes.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS — unit test passes.
- Exit criterion — `ruff check`, `ruff format --check`, `docker compose config -q`, and `pytest -q` all pass: PASS — see verification runs below.
- Scope / safety guardrails: PASS — no secrets committed; retrieved context and repository data stay wrapped as untrusted data.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `95 passed, 1 skipped, 2 warnings in 10.63s` (exit 0)
- `git status --short` -> modified `.agents/conversations/M07.1-live-smoke-adversarial/implementation.md`, `.agents/conversations/M07.1-live-smoke-adversarial/review.md`, `.gitignore`, `src/difflore/docs/service.py`, `tests/unit/test_m071_smoke_fixes.py`; latest commit `c47c20d`
- `docker compose exec -T api python -c "..."` before rebuild -> old code present (`False False False`)
- `docker compose up -d --build --force-recreate api` -> image rebuilt, container recreated; `/ready` -> `{"status":"ready", ...}` with all dependencies `ok`
- `docker compose exec -T api python -c "..."` after rebuild -> `new_code: True`
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` -> `HTTP 422 total_time=137.307257s`; body `{"request_id": "4804ed2a241742c59bc7d87d30a67987", "error": {"code": "validation_error", "message": "LLM did not produce a valid unified_diff for the documentation proposal", "details": {}}}`
- `docker compose logs api --since 5m` -> Ollama `POST http://host.docker.internal:11434/api/chat` returned `HTTP/1.1 200 OK` at `15:44:50` for request `4804ed2a...`; `POST /api/v1/docs/propose` completed with `status_code: 422`, `duration_ms: 137307`
- `ls artifacts/docs/4804ed2a241742c59bc7d87d30a67987` -> not found; `select count(*) from action_approvals` -> `0`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction test still passes with updated caps (`tests/unit/test_m071_smoke_fixes.py:283-286`).
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 3): Open — live `/docs/propose` now finishes under the 180s timeout, but returns HTTP 422 instead of a proposal. See Findings below.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:319-327; src/difflore/docs/service.py:135-146

The live `/docs/propose` request no longer fails with HTTP 503, but it still does not produce a documentation proposal. After the LLM call returned HTTP 200, `propose_docs` raised `ValidationError` (HTTP 422) because `_parse_docs_json` did not yield a non-empty `unified_diff`. No `proposed.diff` or `discovery.json` artifact was written and no `action_approvals` row was created. In addition, the live call took `137307 ms`, which is under the user's local `LLM_REQUEST_TIMEOUT_SECONDS=180.0` override but above the project default `120.0` from `Settings` and `.env.example`, so it would still time out on the default configuration.

Expected:
- Live `POST /api/v1/docs/propose` against indexed `debkrm/Difflore` must return HTTP 200 with an `awaiting_approval` proposal, write `docs/{request_id}/discovery.json`, and create a pending `action_approvals` row within the configured timeout.
- The prompt and generation limits must leave the local model enough room to return a complete JSON object with a non-empty `unified_diff` (for example, request a smaller/simpler diff, allow a larger completion budget or a separate file-sized generation, or relax `max_tokens=900` so JSON is not cut off), and the total work must fit inside the documented default timeout.

Evidence:
- Live request `4804ed2a241742c59bc7d87d30a67987`: `HTTP 422`, `total_time=137.307257s`, error `"LLM did not produce a valid unified_diff for the documentation proposal"`.
- API log: Ollama `/api/chat` returned `HTTP/1.1 200 OK` at `2026-12-27T15:44:50Z`; middleware logged `status_code: 422`, `duration_ms: 137307`.
- `src/difflore/docs/service.py:319` sends `max_tokens=900`; `service.py:321-327` parses the output and raises when `unified_diff` is empty; `service.py:135-146` returns `{}` for invalid JSON, so a token-truncated or malformed JSON reply becomes the same 422.
- `ls artifacts/docs/4804ed2a241742c59bc7d87d30a67987` -> no such directory; `action_approvals` count -> `0`.
- Default timeout is `120.0` (`src/difflore/core/config.py:49`, `.env.example:26`); the local `.env` uses `180.0`, and the request still took 137s.

## Review Round 5

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged; `api` container reaches Ollama at `http://host.docker.internal:11434`.
- Goal item 2 — Ollama CPU timeout and oversized `/docs` discovery prompt: FAIL — live `POST /api/v1/docs/propose` for `debkrm/Difflore` now completes under the timeout (92.5s) but returns HTTP 422 at diff validation; still no proposal, artifacts, or `action_approvals` row. See Finding 1.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged from Round 3.
- Goal item 4 — `/fix` non-test boilerplate excluded from test discovery: PASS — unchanged from Round 3.
- Work item — Compact the discovery payload sent to the LLM in `DocsService.propose_docs` while preserving full `discovery.json` artifact and API response: PASS — `src/difflore/docs/service.py:287-320` uses tighter caps (`routes[:8]`, `schemas[:5]`, `symbol_links[:5]`, `existing_doc_files[:5]` with `headings[:5]`, `missing_routes[:8]`, `stale_routes[:8]`, `missing_schemas[:8]`), compact JSON, and preserves `discovery_dict` for `discovery.json` after validation.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and documented in `.env.example`: FAIL — default is now `180.0` (`src/difflore/core/config.py:49`, `.env.example:26`), not the `120.0` specified by the milestone. See Finding 2.
- Exit criterion — `/docs` prompt uses a compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified and live Ollama call completed well inside the 180s timeout.
- Exit criterion — `/ask` seeds initial grounded retrieval context and citations when `retrieval_service` is present without breaking existing ReAct tool-call tests: PASS — full suite passes.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS — unit test passes.
- Exit criterion — `ruff check`, `ruff format --check`, `docker compose config -q`, and `pytest -q` all pass: PASS — see verification runs below.
- Scope / safety guardrails: PASS — no secrets committed; retrieved context and repository data stay wrapped as untrusted data; diff validation enforces doc-only changes and verified citations.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `96 passed, 1 skipped, 2 warnings in 10.75s` (exit 0)
- `docker compose up -d --build --force-recreate api` -> image rebuilt, container recreated; `/ready` -> `{"status":"ready", ...}` with all dependencies `ok`
- `docker compose exec -T api python -c "..."` -> `new_code: True timeout_default: 180.0`
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` -> `HTTP 422 total_time=92.476631s`; body `{"request_id": "57f0cd274e5d4e37ad8ebc1bd170f566", "error": {"code": "validation_error", "message": "Generated documentation diff failed validation: README.md: unbalanced fenced code block in added documentation; Cited file path 'evals/datasets/m00_baseline_benchmark.js' does not exist in indexed repository; ...; Cited file path 'implementation.md' does not exist in indexed repository"}}`
- `docker compose logs api --since 4m` -> Ollama `POST http://host.docker.internal:11434/api/chat` returned `HTTP/1.1 200 OK` at `15:55:03Z` for request `57f0cd27...`; `POST /api/v1/docs/propose` completed with `status_code: 422`, `duration_ms: 92476`
- `ls artifacts/docs/57f0cd274e5d4e37ad8ebc1bd170f566` -> not found; `select count(*) from action_approvals` -> `0`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction test still passes with updated caps (`tests/unit/test_m071_smoke_fixes.py:283-286`).
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 3 / Round 4): Open — live `/docs/propose` now finishes under the timeout, but still returns HTTP 422 instead of a proposal. See Finding 1 below.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:152-180; src/difflore/docs/service.py:367-408

The live `/docs/propose` request now fits the timeout (92.5s, under the 180s default), but it still does not produce a proposal. The model reply failed diff validation: an unbalanced fenced code block was added to `README.md`, and the added content cited `evals/datasets/m00_baseline_benchmark.js` and `implementation.md`, which are not in the indexed repository. The service then raised `ValidationError` (HTTP 422). No `proposed.diff` or `discovery.json` artifact was written and no `action_approvals` row was created. The new fallback at `service.py:372-392` uses raw `llm_resp.content.strip()` as `append_markdown` when JSON parsing fails or `append_markdown` is missing, and `max_tokens=450` can truncate the reply mid-fence or mid-JSON; the fallback also appends model-written citations instead of always adding the verified retrieved chunk citations.

Expected:
- Live `POST /api/v1/docs/propose` against indexed `debkrm/Difflore` must return HTTP 200 with an `awaiting_approval` proposal, write `docs/{request_id}/discovery.json`, and create a pending `action_approvals` row within the configured timeout.
- The fallback must not append raw unparsed model output (malformed JSON, truncated fences, or hallucinated citations) to a documentation file. It should accept only valid parsed `append_markdown`/`unified_diff` content, ensure the result is complete and balanced, and always include citations grounded in retrieved chunks (for example, always add the `Sources:` block from retrieved citations and strip or reject non-indexed citation paths), or bound/parse the model reply so a complete valid response is produced.

Evidence:
- Live request `57f0cd274e5d4e37ad8ebc1bd170f566`: `HTTP 422`, `total_time=92.476631s`, errors: `"README.md: unbalanced fenced code block in added documentation"`, `"Cited file path 'evals/datasets/m00_baseline_benchmark.js' does not exist in indexed repository"` (twice), `"Cited file path 'implementation.md' does not exist in indexed repository"`.
- API log: Ollama `/api/chat` returned `HTTP/1.1 200 OK` at `2026-12-27T15:55:03Z`; middleware logged `status_code: 422`, `duration_ms: 92476`.
- `src/difflore/docs/service.py:367` sends `max_tokens=450`; `service.py:384` sets `append_md = llm_resp.content.strip()`; `service.py:385-392` builds a diff from that text; `service.py:404` raises the validation error.
- `ls artifacts/docs/57f0cd274e5d4e37ad8ebc1bd170f566` -> no such directory; `action_approvals` count -> `0`.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/core/config.py:49; .env.example:26; tests/unit/test_m071_smoke_fixes.py:29

The milestone work item requires the default `llm_request_timeout_seconds` to be increased to `120.0`, but Implementation Round 4 raised the default to `180.0` (and renamed the test to `test_default_llm_timeout_is_180_seconds`). The live `/docs/propose` request now completes in 92.5s, so the default change to 180s is not required to pass the live smoke test and deviates from the milestone text.

Expected:
- Keep the default at `120.0` as specified in `milestone.md` (and update `.env.example` and the unit test to match), or have the milestone contract updated to `180.0` before approval.

Evidence:
- `src/difflore/core/config.py:49`: `llm_request_timeout_seconds: float = Field(default=180.0, gt=1.0)`.
- `.env.example:26`: `LLM_REQUEST_TIMEOUT_SECONDS=180.0`.
- `git diff src/difflore/core/config.py .env.example tests/unit/test_m071_smoke_fixes.py` shows the value changed from `120.0` to `180.0`.

## Review Round 6

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 5
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged.
- Goal item 2 — Ollama CPU timeout and `/docs` discovery prompt: FAIL — timeout is gone, but `/docs/propose` is still not reliable and can emit broken documentation. Independent live run returned HTTP 422; the implementor's live success appended raw truncated JSON to `README.md`. See Finding 1.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged.
- Goal item 4 — `/fix` test discovery excludes boilerplate: PASS — unchanged.
- Work item — Configure `extra_hosts` for `api` and `worker`: PASS — unchanged.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and documented in `.env.example`: FAIL — still `180.0` (`src/difflore/core/config.py:49`, `.env.example:26`). See Finding 2.
- Work item — Compact discovery payload in `DocsService.propose_docs` while preserving full `discovery.json`: PASS — unchanged from Round 5.
- Work item — Seed `ReadOnlyAgentOrchestrator.run` initial retrieval: PASS — unchanged.
- Work item — Exclude `__init__.py`, `conftest.py`, `.gitkeep`, non-code assets in `_collect_test_files`: PASS — unchanged.
- Work item — Add unit tests covering each fix, and run lint/format/Compose/pytest: FAIL — the Round 5 fence auto-close and malformed/truncated reply fallback have no unit test; the existing docs test only covers a clean parsed JSON `append_markdown` reply. See Finding 3.
- Exit criterion — `docker compose config -q` passes with `extra_hosts`: PASS.
- Exit criterion — `/docs` prompt uses compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified; live requests completed in 75s and 114s.
- Exit criterion — `/ask` seeds initial grounded retrieval without breaking ReAct tests: PASS.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS.
- Scope / safety guardrails: PASS — no secrets; untrusted repository data remains wrapped; doc-only diff validation remains enforced. Note: validation currently accepts malformed raw model output as documentation content (Finding 1).

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `96 passed, 1 skipped, 2 warnings in 10.87s` (exit 0)
- `docker compose exec -T api python -c "..."` -> `round5_code: True`, `fence_fix: True` (running `api` has Round 5 code)
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` (independent reviewer run, request `556d90875d1c44cdac49746c67ed2dfa`) -> `HTTP 422 total_time=75.247104s`; body `{"error": {"code": "validation_error", "message": "Generated documentation diff failed validation: Cited file path 'evals/datasets/m00_baseline_benchmark.js' does not exist in indexed repository; ... 'implementation.md' does not exist in indexed repository"}}`
- `ls artifacts/docs/556d90875d1c44cdac49746c67ed2dfa` -> no such directory; `action_approvals` count -> only the prior implementor row (`1`)
- Existing implementor artifact `artifacts/docs/461943d1209f4b4cb86372f7cce9b275/proposed.diff` -> `HTTP 200` row `f9574ade-4536-4564-bf5e-0a7ea25964fa` is `pending` with `touched_files_json = ["README.md"]`, but `proposed.diff` appends raw truncated JSON to `README.md` (see Finding 1).
- `docker compose logs api --since 30m` -> no Round 5 middleware failure lines in the window shown (only `/health` polls); the independent request result is from the HTTP response above.

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction test still passes.
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 3 / Round 4 / Round 5): Open — independent live run returns HTTP 422, and the only live-success artifact contains raw truncated JSON appended to `README.md`. See Finding 1 below.
- Finding 2 (from Round 5): Open — default timeout is still `180.0`, not `120.0`; no milestone contract update. See Finding 2 below.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:152-180; src/difflore/docs/service.py:373-391

The `/docs/propose` fallback still appends raw, unparsed model output. Implementation Round 5 added auto-closing of unbalanced code fences and a `Verified Source Paths` prompt hint, but the underlying fallback is unchanged: `service.py:390` sets `append_md = llm_resp.content.strip()` when JSON parsing fails or `append_markdown` is missing. Two live outcomes show this is still broken:

1. **Independent live run fails with HTTP 422** after 75.2s. The model reply still contained hallucinated citations (`evals/datasets/m00_baseline_benchmark.js`, `implementation.md`) that are not in the indexed repository, so validation rejected the proposal. The fallback only appends verified `Sources:` when no retrieved citation path appears in the addition (`service.py:164`), and it does not strip or replace invalid model-written citation paths.
2. **The implementor's live success (`f9574ade`) is not valid documentation.** Its `proposed.diff` appends a fenced `json` block containing raw truncated model output (`{"append_markdown": ... "pr_body": "This PR updates the README.md file ... and missing`) directly into `README.md`. The fence auto-close at `service.py:161-162` balances the truncated block, so validation passes even though the proposal is a JSON dump cut off mid-sentence. The model reply was clearly truncated at `max_tokens=600`, and `_parse_docs_json` returned `{}` (`service.py:375`), causing the raw fallback to run.

Expected:
- Live `/docs/propose` must consistently return a proposal whose `proposed.diff` contains real Markdown documentation, not raw JSON, truncated text, or hallucinated citations.
- The service must not append raw unparsed model output (`llm_resp.content`) to a documentation file. Accept only parsed `append_markdown`/`markdown`/`content` fields or a validated `unified_diff`/`diff` block; if the reply is truncated or unparseable, raise a clear validation error or retry/fallback deterministically.
- Verified citations must be grounded in retrieved chunks. Replace or strip model-written citation paths that are not in `indexed_files` (or always append the retrieved `Sources:` block and validate against it), instead of skipping the verified block when the model wrote any citation path.
- Ensure the response fits within `max_tokens` or verify parse completeness before building the diff; auto-closing fences alone hides truncation.

Evidence:
- Independent live request `556d90875d1c44cdac49746c67ed2dfa`: `HTTP 422`, errors: `"Cited file path 'evals/datasets/m00_baseline_benchmark.js' does not exist in indexed repository"` (twice), `"Cited file path 'implementation.md' does not exist in indexed repository"`.
- `artifacts/docs/461943d1209f4b4cb86372f7cce9b275/proposed.diff` contains `+```json`, `+{`, `+  "append_markdown": ...`, `+  "pr_body": "This PR updates the README.md file to match the current code documentation. It includes a list of API routes, schemas, symbol links, and missing`, then a closing fence added by the auto-balance, followed by `Sources:`.
- `src/difflore/docs/service.py:161-162` auto-closes unbalanced fences; `service.py:164` conditionally adds sources; `service.py:373` sets `max_tokens=600`; `service.py:375` parses JSON; `service.py:390` uses raw `llm_resp.content.strip()` as `append_md`.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/core/config.py:49; .env.example:26; tests/unit/test_m071_smoke_fixes.py:29

Implementation Round 5 did not address Review Round 5 Finding 2. The default `llm_request_timeout_seconds` is still `180.0`, while the milestone work item requires `120.0`. Live requests took 75s (independent run) and 114s (implementor run), both under 120s, so the 180s default is not required to pass the live smoke test.

Expected:
- Keep the default at `120.0` as specified in `milestone.md` (and update `.env.example` and the unit test to match), or have the milestone contract updated to `180.0` before approval.

Evidence:
- `src/difflore/core/config.py:49`: `llm_request_timeout_seconds: float = Field(default=180.0, gt=1.0)`.
- `.env.example:26`: `LLM_REQUEST_TIMEOUT_SECONDS=180.0`.
- `tests/unit/test_m071_smoke_fixes.py:29`: `def test_default_llm_timeout_is_180_seconds()`.

## Finding 3

Severity: Minor
Status: Open
Location: tests/unit/test_m071_smoke_fixes.py:298

No unit test covers the Round 5 fallback behavior for malformed, truncated, or hallucinated-citation replies. `test_docs_service_append_markdown_fallback_builds_valid_diff` only feeds valid JSON with a clean `append_markdown` string. That is why the raw truncated JSON output from the live run was not caught by the unit suite.

Expected:
- Add unit tests showing that a truncated/malformed JSON reply and a reply with non-indexed citation paths are rejected or cleaned into valid Markdown, and that the fallback never appends raw unparsed JSON to the documentation file.

Evidence:
- `tests/unit/test_m071_smoke_fixes.py:298-427` uses `json.dumps({"append_markdown": "## API\n\nAdded `GET /ping` endpoint.", "summary": "Document /ping endpoint"})`; no test exercises invalid JSON, truncated content, an unbalanced fence without auto-close, or a hallucinated citation path.

## Review Round 7

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 6
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged.
- Goal item 2 — Ollama CPU timeout and `/docs` discovery prompt: FAIL — live `POST /api/v1/docs/propose` still fails (HTTP 422 after 128s) and now exceeds the restored 120s default timeout. See Findings 1 and 2.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged.
- Goal item 4 — `/fix` test discovery excludes boilerplate: PASS — unchanged.
- Work item — Configure `extra_hosts` for `api` and `worker`: PASS — unchanged.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and documented in `.env.example`: PASS — `src/difflore/core/config.py:49` and `.env.example:26` now use `120.0`; test renamed to `test_default_llm_timeout_is_120_seconds`.
- Work item — Compact discovery payload in `DocsService.propose_docs` while preserving full `discovery.json`: PASS — unchanged.
- Work item — Seed `ReadOnlyAgentOrchestrator.run` initial retrieval: PASS — unchanged.
- Work item — Exclude `__init__.py`, `conftest.py`, `.gitkeep`, non-code assets in `_collect_test_files`: PASS — unchanged.
- Work item — Add unit tests covering each fix, and run lint/format/Compose/pytest: PASS — new test `test_docs_service_rejects_malformed_json_and_unbalanced_fences_and_sanitizes_citations` at `tests/unit/test_m071_smoke_fixes.py:431` covers malformed JSON, unbalanced fences, and citation sanitization; offline checks pass.
- Exit criterion — `docker compose config -q` passes with `extra_hosts`: PASS.
- Exit criterion — `/docs` prompt uses compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified; live request ran under local `.env` override (180s).
- Exit criterion — `/ask` seeds initial grounded retrieval without breaking ReAct tests: PASS.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS.
- Scope / safety guardrails: PASS — no secrets; untrusted data wrapped; doc-only validation enforced. Raw unparsed model output is no longer appended to docs.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `97 passed, 1 skipped, 2 warnings in 10.88s` (exit 0)
- `grep -n "llm_request_timeout_seconds" src/difflore/core/config.py` -> line 49 `default=120.0`; `.env.example:26` -> `LLM_REQUEST_TIMEOUT_SECONDS=120.0`
- `docker compose up -d --build --force-recreate api` -> image rebuilt and container recreated; `/ready` -> all dependencies `ok`
- `docker compose exec -T api python -c "..."` -> `round6_code: True default_timeout: 180.0` (container env uses local `.env` override `180.0`; source default is `120.0`)
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` (independent reviewer run, request `80e5be20ca584803aa2042acbe2fe2be`) -> `HTTP 422 total_time=128.000746s`; body `{"request_id": "80e5be20ca584803aa2042acbe2fe2be", "error": {"code": "validation_error", "message": "LLM did not produce a valid unified_diff or append_markdown for the documentation proposal"}}`
- `docker compose logs api --since 5m` -> Ollama `POST http://host.docker.internal:11434/api/chat` returned `HTTP/1.1 200 OK` at `16:14:32Z`; middleware logged `status_code: 422`, `duration_ms: 128000`
- `ls artifacts/docs/80e5be20ca584803aa2042acbe2fe2be` -> no such directory; `action_approvals` count -> `1` (the old `f9574ade` pending row; no new row)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction unchanged and passing.
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 6, tracking Round 3–5): Open — raw fallback was removed, but live `/docs/propose` still fails. See Finding 1 below.
- Finding 2 (from Round 6): Resolved — default timeout restored to `120.0` in `config.py` and `.env.example`; unit test matches.
- Finding 3 (from Round 6): Resolved — new unit test covers malformed JSON, unbalanced fences, and citation sanitization.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:203-215; src/difflore/docs/service.py:387-416

Removing the raw-content fallback fixed the garbage-document behavior, but live `/docs/propose` still does not produce a proposal. My independent live request returned HTTP 422 after 128s with `"LLM did not produce a valid unified_diff or append_markdown for the documentation proposal"`. The Ollama call returned HTTP 200, so the model replied, but the reply did not parse as a JSON object with `append_markdown`/`unified_diff` and the service raised `ValidationError`. No artifact or approval was created. There is no retry or deterministic recovery when the small local model omits the expected JSON shape or gets cut off. Implementation Round 6 did not include a live `/docs/propose` run in its verification checks.

Expected:
- Live `POST /api/v1/docs/propose` against indexed `debkrm/Difflore` must return HTTP 200 with an `awaiting_approval` proposal, write `docs/{request_id}/discovery.json`, and create a pending `action_approvals` row.
- Handle the real small-model reply robustly: extract JSON even when wrapped in prose/fences, retry once or use a deterministic grounded fallback (built from retrieved chunks/discovery rather than raw model text), and reject only truly unusable output. Never append raw unparsed model text.

Evidence:
- Live request `80e5be20ca584803aa2042acbe2fe2be`: `HTTP 422`, `total_time=128.000746s`, error message `"LLM did not produce a valid unified_diff or append_markdown for the documentation proposal"`.
- `src/difflore/docs/service.py:387` sends `max_tokens=700`; `service.py:389` parses with `_parse_docs_json`; `service.py:412-416` raises `ValidationError` when no diff or append markdown was parsed.
- `ls artifacts/docs/80e5be20ca584803aa2042acbe2fe2be` -> no such directory; `action_approvals` count -> `1` (no row created for request `80e5be20...`).

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/core/config.py:49; src/difflore/docs/service.py:387

The default timeout is correctly restored to 120s, but the live `/docs/propose` request took 128.0s under the local `.env` override of 180s. Under the documented default of 120s, the same request would time out before the model reply is used. The milestone goal is to resolve the CPU timeout for `/docs`.

Expected:
- A live `/docs/propose` request against `debkrm/Difflore` with `qwen2.5-coder:3b` must finish within the documented 120s default timeout under normal local CPU conditions, or the timeout/prompt design must be adjusted (for example, reducing prompt/response size or adding a clear bounded timeout result) so the default-config live smoke test passes.

Evidence:
- Independent live request `80e5be20ca584803aa2042acbe2fe2be`: `total_time=128.000746s`; API middleware `duration_ms: 128000`.
- Container env showed `default_timeout: 180.0` from local `.env`; source default is `120.0` at `src/difflore/core/config.py:49` and `.env.example:26`. With 120s, the request would hit the client timeout at 120s.

## Review Round 8

Status: CHANGES REQUESTED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 7
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged.
- Goal item 2 — Ollama CPU timeout and `/docs` discovery prompt: PASS — live `POST /api/v1/docs/propose` returned HTTP 200 in 57.2s, within the 120s default; rebuilt `api` has Round 7 code.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged.
- Goal item 4 — `/fix` test discovery excludes boilerplate: PASS — unchanged.
- Work item — Configure `extra_hosts` for `api` and `worker`: PASS — unchanged.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and documented in `.env.example`: PASS — `src/difflore/core/config.py:49`, `.env.example:26`.
- Work item — Compact discovery payload in `DocsService.propose_docs` while preserving full `discovery.json`: PASS — `discovery.json` artifact is 227,138 bytes with 24 routes and 507 `symbol_links`; prompt caps are tightened.
- Work item — Seed `ReadOnlyAgentOrchestrator.run` initial retrieval: PASS — unchanged.
- Work item — Exclude `__init__.py`, `conftest.py`, `.gitkeep`, non-code assets in `_collect_test_files`: PASS — unchanged.
- Work item — Add unit tests covering each fix, and run lint/format/Compose/pytest: PASS — new `test_parse_docs_json_handles_nested_braces_in_route_paths` and extended docs tests pass.
- Exit criterion — `docker compose config -q` passes with `extra_hosts`: PASS.
- Exit criterion — `/docs` prompt uses compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified; live call completed in 57.2s.
- Exit criterion — `/ask` seeds initial grounded retrieval without breaking ReAct tests: PASS.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS.
- M07 regression check — generated `/docs` proposals keep source citations: FAIL — live proposal has `citations: []` and no `Sources:` section; retrieval dropped all chunks. See Finding 1.
- Scope / safety guardrails: PASS — no secrets; untrusted data wrapped; doc-only validation enforced.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `98 passed, 1 skipped, 2 warnings in 10.80s` (exit 0)
- `docker compose up -d --build --force-recreate api` -> image rebuilt and container recreated; `/ready` -> all dependencies `ok`
- `docker compose exec -T api python -c "..."` -> `round7_code: True`
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` (independent reviewer run, request `30fb41266b34454d89be945451a13176`) -> `HTTP 200 total_time=57.179732s`; `status: awaiting_approval`, `touched_files: ['README.md']`, `artifact_ref: docs/30fb41266b34454d89be945451a13176/proposed.diff`, `citations: []`, `validation_warnings: []`
- `docker compose logs api --since 3m` -> Ollama `/api/chat` returned `HTTP/1.1 200 OK`; middleware logged `status_code: 200`, `duration_ms: 57178`
- Artifacts/approvals -> `artifacts/docs/30fb41266b34454d89be945451a13176/discovery.json` (227,138 bytes) and `proposed.diff` (651 bytes) exist; `action_approvals` row `3b6b8cbd-5f21-443c-b073-ca406013614b` is `pending` for request `30fb4126...` with `["README.md"]`
- Read-only retrieval probe inside `api` container with `/docs` query `README.md` and repo/branch filters -> `budget 1000 results 2 citations 0 chars 0 dropped 2`; `budget 2000 results 2 citations 0 chars 0 dropped 2`; results were `.agents/conversations/M00-product-definition/review.md` (`content_len=1986`) and `tests/unit/test_docs_discovery_and_validator.py` (`content_len=8894`)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction unchanged and passing.
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 7, tracking Round 3–6): Resolved — live `/docs/propose` now returns HTTP 200 with `awaiting_approval`, writes artifacts, creates an approval row, and uses clean deterministic markdown instead of raw JSON. See new Finding 1 for the citation gap.
- Finding 2 (from Round 7): Resolved — live request took 57.2s, below the 120s default.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:373-376; src/difflore/docs/service.py:164-185; src/difflore/docs/service.py:218-249; src/difflore/rag/retrieval.py:156-162

The live `/docs/propose` request now succeeds, but the generated proposal has no source citations. The API response has `citations: []`, and `proposed_diff` appends only `## Documentation Sync Notes (`README.md`)` with lists of routes/schemas and no `Sources:` section. The cause is the new `/docs` retrieval budget: `service.py:373-376` sets `top_k=2` and `char_budget=min(..., 1000)`. Both retrieved chunks (1,986 chars and 8,894 chars) exceed the budget and are dropped by `assemble_context` (`retrieval.py:156-162`), so `context_text` and `citations` are both empty. `_build_append_markdown_diff` only appends `Sources:` when `citations` is non-empty (`service.py:177-184`). Validation still passes because the heading contains `README.md` (the target doc path), which matches the citation regex and exists in `indexed_files`, even though it is not a source citation.

Expected:
- Live `/docs` proposals must include verified source citations grounded in retrieved repository chunks, as required by Milestone 7 work item "Generate documentation proposals with source citations."
- Retrieval must keep at least one relevant chunk within budget (for example, raise the `/docs` char budget, trim long chunks to the remaining budget, or select smaller chunks) so citations are non-empty when results exist.
- Citation validation should not treat the edited target document path as the only source citation.

Evidence:
- Live response `30fb41266b34454d89be945451a13176`: `citations: []`; `proposed_diff` contains `+## Documentation Sync Notes (`README.md`)`, `+### Potentially Stale Documented Routes`, `+### Undocumented Schemas` and no `Sources:` line.
- Retrieval probe: `budget 1000 results 2 citations 0 chars 0 dropped 2`; `budget 2000 results 2 citations 0 chars 0 dropped 2` for `.agents/conversations/M00-product-definition/review.md` (1,986 chars) and `tests/unit/test_docs_discovery_and_validator.py` (8,894 chars).
- `src/difflore/docs/service.py:374-376` sets `top_k=2`, `char_budget=min(self._settings.retrieval_context_char_budget, 1000)`; `service.py:177` only adds `Sources:` when `citations` is non-empty; `service.py:224` puts the target path in the deterministic heading; `service.py:456` calls `validate_docs_diff(..., require_citations=True)`.
- `src/difflore/rag/retrieval.py:160-162` drops any chunk block that exceeds `char_budget` instead of trimming it, producing zero context when all top chunks are large.

## Review Round 9

Status: APPROVED

- **Date:** 2026-12-27
- **Reviewed Implementation Round:** Round 8
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Goal item 1 — Docker Linux host networking (`host.docker.internal`): PASS — unchanged.
- Goal item 2 — Ollama CPU timeout and `/docs` discovery prompt: PASS — live `POST /api/v1/docs/propose` returned HTTP 200 in 73.0s, below the 120s default; rebuilt `api` has Round 8 code.
- Goal item 3 — `/ask` grounding for small local models: PASS — unchanged.
- Goal item 4 — `/fix` test discovery excludes boilerplate: PASS — unchanged.
- Work item — Configure `extra_hosts` for `api` and `worker`: PASS — unchanged.
- Work item — Default `llm_request_timeout_seconds` increased to `120.0` and documented in `.env.example`: PASS — `src/difflore/core/config.py:49`, `.env.example:26`.
- Work item — Compact discovery payload in `DocsService.propose_docs` while preserving full `discovery.json`: PASS — `discovery.json` artifact is 227,138 bytes with 24 routes and 507 `symbol_links`; prompt caps remain tightened.
- Work item — Seed `ReadOnlyAgentOrchestrator.run` initial retrieval: PASS — unchanged.
- Work item — Exclude `__init__.py`, `conftest.py`, `.gitkeep`, non-code assets in `_collect_test_files`: PASS — unchanged.
- Work item — Add unit tests covering each fix, and run lint/format/Compose/pytest: PASS — new tests for chunk trimming and target-doc citation rejection pass.
- Exit criterion — `docker compose config -q` passes with `extra_hosts`: PASS.
- Exit criterion — `/docs` prompt uses compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`: PASS — code verified; live call completed in 73.0s.
- Exit criterion — `/ask` seeds initial grounded retrieval without breaking ReAct tests: PASS.
- Exit criterion — `_collect_test_files` excludes `__init__.py` and `conftest.py`: PASS.
- Exit criterion — `ruff check`, `ruff format --check`, and `pytest -q` all pass: PASS.
- M07 regression check — generated `/docs` proposals keep source citations: PASS — live proposal has 1 retrieved citation, a `Sources:` section, and `validation_warnings: []`; validator rejects target-only citations.
- Scope / safety guardrails: PASS — no secrets; untrusted data wrapped; doc-only validation enforced.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `103 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0 (`COMPOSE_OK`)
- `.venv/bin/pytest -q` -> `100 passed, 1 skipped, 2 warnings in 10.86s` (exit 0)
- `docker compose up -d --build --force-recreate api` -> image rebuilt and container recreated; `/ready` -> all dependencies `ok`
- `docker compose exec -T api python -c "..."` -> `round8_code: True`
- Live `POST /api/v1/docs/propose` for `{"target": "README.md", "repository": "debkrm/Difflore"}` (independent reviewer run, request `e46b102282eb4b1089031f240558e2b8`) -> `HTTP 200 total_time=73.009094s`; `status: awaiting_approval`, `touched_files: ['README.md']`, `artifact_ref: docs/e46b102282eb4b1089031f240558e2b8/proposed.diff`, `citations` count `1` (`.agents/conversations/M00-product-definition/review.md`, L121-L128), `validation_warnings: []`
- Live `proposed_diff` includes `Sources:` and `- `.agents/conversations/M00-product-definition/review.md#L121-L128` (`Independent Verification Runs`)`.
- `docker compose logs api --since 3m` -> Ollama `/api/chat` returned `HTTP/1.1 200 OK`; middleware logged `status_code: 200`, `duration_ms: 73007`
- Artifacts/approvals -> `artifacts/docs/e46b102282eb4b1089031f240558e2b8/discovery.json` (227,138 bytes) and `proposed.diff` (767 bytes) exist; `action_approvals` row `464c8de1-f870-407e-8780-4eac7a126f62` is `pending` for request `e46b1022...` with `["README.md"]`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — docs compaction unchanged and passing.
- Finding 2 (from Round 1): Resolved — initial retrieval failure logging unchanged.
- Finding 3 (from Round 1): Resolved — totals and `truncated` flag unchanged.
- Finding 1 (from Round 8): Resolved — live `/docs/propose` now includes a retrieved source citation and `Sources:` section; retrieval trims the first oversized chunk (`assemble_context`) and validator rejects target-only citations; live response has `citations` count `1` and `validation_warnings: []`.
- Finding 1 (from Round 7): Resolved — live request returns HTTP 200 with `awaiting_approval` and artifacts; 57.2s previously and 73.0s now, both under the 120s default.
- Finding 2 (from Round 7): Resolved — live request completed within the 120s default.

### Findings

No open findings.
