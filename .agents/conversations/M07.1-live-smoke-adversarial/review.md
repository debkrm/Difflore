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
