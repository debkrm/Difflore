# Milestone 7.1 — Live Smoke-Test & Adversarial Hardening Round

## Goal

Resolve real-world integration, timeout, grounding, and test-selection issues uncovered during live Docker Compose + Ollama (`qwen2.5-coder:3b`) + Qdrant smoke testing of Milestones 1–7.

## Live Smoke-Test Issues Identified

1. **Docker Linux Host Networking (`docker-compose.yml`):**
   - `api` and `worker` containers failed to resolve `host.docker.internal` on Linux (`[Errno -2] Name or service not known`) when connecting to host Ollama.
2. **Ollama CPU Timeout & Oversized `/docs` Discovery Prompt (`config.py`, `.env.example`, `docs/service.py`):**
   - `llm_request_timeout_seconds` defaulted to `60.0s`, causing `/api/v1/docs/propose` to time out on CPU (`Ollama request failed: timed out`).
   - `DocsService.propose_docs` serialized the entire `discovery_dict` (including every `symbol_links` entry across 168 files) into the LLM prompt, blowing up the `4096`-token local context window.
3. **`/ask` Grounding Gap for Small Local Models (`agent/orchestrator.py`):**
   - Small local models (e.g., `qwen2.5-coder:3b`) frequently answer in prose on step 1 without emitting ReAct tool-call JSON, resulting in `citations: []` and ungrounded answers.
4. **Non-Test Boilerplate in `/fix` Test Discovery (`tools/fix_tools.py`):**
   - `_collect_test_files` matched `tests/__init__.py` and `tests/conftest.py` as runnable test targets in `selected_tests`.

## Work Items

- Configure `extra_hosts: ["host.docker.internal:host-gateway"]` for `api` and `worker` in `docker-compose.yml`.
- Increase default `llm_request_timeout_seconds` to `120.0` in `Settings` and document `LLM_REQUEST_TIMEOUT_SECONDS` in `.env.example`.
- Compact the discovery payload sent to the LLM in `DocsService.propose_docs` while preserving the full `discovery.json` artifact and API response.
- Seed `ReadOnlyAgentOrchestrator.run` with an initial bounded hybrid retrieval pass (when `retrieval_service` is available) wrapped in `<untrusted_repository_data>` so even single-step prose answers from small models are grounded with verified citations.
- Exclude non-test helper/boilerplate files (`__init__.py`, `conftest.py`, `.gitkeep`, non-code assets) from `_collect_test_files` in `src/difflore/tools/fix_tools.py`.
- Add unit tests covering each fix and re-run full lint, format, Compose validation, and `pytest`.

## Exit Criteria

- `docker compose config -q` passes with `extra_hosts` configured.
- `/docs` prompt uses a compacted discovery summary and respects configurable `LLM_REQUEST_TIMEOUT_SECONDS`.
- `/ask` seeds initial grounded retrieval context and citations when `retrieval_service` is present without breaking existing ReAct tool-call tests.
- `_collect_test_files` excludes `__init__.py` and `conftest.py`.
- `ruff check`, `ruff format --check`, and `pytest -q` all pass.
