# Milestone 4 Implementation Log

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M04-readonly-ask-agent
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `src/difflore/core/config.py` and `.env.example`: Added M04 agent, LLM timeout, and read-only tool settings (`agent_max_steps`, `agent_token_budget`, `agent_tool_timeout_seconds`, `agent_tool_max_output_bytes`, `agent_memory_max_messages`, `search_web_enabled`, `openai_model`, `anthropic_model`, `llm_request_timeout_seconds`).
- `src/difflore/agent/llm.py`: Implemented `LLMAdapter` protocol, `OllamaLLMAdapter` (free-build default), optional `OpenAILLMAdapter` and `AnthropicLLMAdapter`, `DeterministicLLMAdapter` for offline testing/fallback, and `create_llm_adapter`.
- `src/difflore/tools/base.py`, `src/difflore/tools/readonly.py`, and `src/difflore/tools/registry.py`: Implemented `ReadOnlyToolRegistry` enforcing `ActionClass.READ_ONLY` only, Pydantic input validation, per-tool timeouts, UTF-8 output byte caps, secret redaction, canonical path containment, `ToolExecution` telemetry persistence, and all five read-only tools (`search_code`, `read_file`, `list_repository`, `get_git_history`, `search_web`).
- `src/difflore/agent/memory.py` and `src/difflore/agent/orchestrator.py`: Implemented `ConversationMemoryStore` scoped to `(workspace_id, repository_id, user_id)` and `ReadOnlyAgentOrchestrator` with explicit `AgentState`, bounded ReAct loop (`max_steps`, `token_budget`, `cancel_event`), `<untrusted_repository_data>` prompt-injection framing, SSE `AgentStreamEvent` emission, citations, and confidence/uncertainty notes.
- `src/difflore/agent/ask_service.py`, `src/difflore/api/routes/v1/ask.py`, `src/difflore/api/deps.py`, `src/difflore/api/schemas.py`, and `src/difflore/api/routes/v1/router.py`: Added `AskService`, `POST /api/v1/ask`, `POST /api/v1/ask/stream` (SSE), and `GET /api/v1/conversations/{conversation_id}/messages`.
- `src/difflore/bot/discord_bot.py`: Implemented `DiscordAskBot` using `httpx` and `websockets` to register `/ask`, acknowledge interactions, call `/api/v1/ask`, and format grounded replies within Discord's 2000-char limit.
- `tests/unit/test_llm_and_tools.py`, `tests/unit/test_agent_orchestrator.py`, `tests/integration/test_ask_service_and_memory.py`, and `tests/e2e/test_ask_api_e2e.py`: Added unit, integration, and e2e tests covering LLM adapters, read-only tool guardrails, bounded ReAct loop, Discord bot interaction handling, scoped memory persistence, and `/ask` + `/ask/stream` SSE flow.

### Verification Checks Run
- `.venv/bin/pytest tests -q` -> `59 passed, 1 skipped, 2 warnings in 4.52s` (exit 0; skipped test is in `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset).
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0).
- `.venv/bin/ruff format --check src tests` -> `74 files already formatted` (exit 0).
- `docker compose config -q` -> exit 0.

### Assumptions & Tradeoffs
- Implemented `DiscordAskBot` directly over Discord Gateway v10 (`websockets`) and REST (`httpx`) rather than adding `discord.py` as a new dependency, keeping the runtime lightweight and testable with mock transports.
- `read_file`, `list_repository`, and `get_git_history` support both a local repository checkout (`repo_dir`) and fallback reconstruction from PostgreSQL `CodeChunk`, `IndexedFile`, and `Branch` records when no local checkout directory is mounted.

### Known Issues / Notes for Reviewer
- Live Ollama and live Discord Gateway connections were not exercised in this offline environment; both are verified via `httpx.MockTransport` and `DeterministicLLMAdapter` unit/integration/e2e tests.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M04-readonly-ask-agent
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1 through 10

### Completed Work
- `src/difflore/tools/registry.py`: Replaced `with ThreadPoolExecutor(...)` with explicit `pool.shutdown(wait=False, cancel_futures=True)` in `finally` so timed-out tool calls return within `agent_tool_timeout_seconds` instead of blocking on handler completion (Finding 1).
- `src/difflore/tools/base.py`: Updated `truncate_utf8` to reserve space for the truncation suffix so returned UTF-8 byte length is strictly `<= max_bytes` (Finding 4).
- `src/difflore/agent/orchestrator.py`: Sanitized `source` and escaped `<untrusted_repository_data` / `</untrusted_repository_data` tags in `wrap_untrusted_data`, using validated `tool_result.tool_name` (Finding 2); clamped `state.confidence` to `"low"` when no citations were gathered (Finding 5); passed remaining token budget as `max_tokens`, checked `cancel_event` and `tokens_used > token_budget` immediately after `llm.generate()` (Finding 7); emitted PRD-aligned SSE `status` stages (`retrieving`, `reading`, `synthesizing`) (Finding 8).
- `src/difflore/agent/ask_service.py`: Skipped persisting cancelled turns (`db.rollback()` when `state.status == "cancelled"`) (Finding 7).
- `src/difflore/api/routes/v1/ask.py`: Added `user_id`, `user_external_id`, and `repository_id` scoping to `GET /api/v1/conversations/{conversation_id}/messages` (Finding 6), and increased SSE worker join timeout on stream teardown (Finding 7).
- `docker/Dockerfile.bot`, `docker-compose.yml`, `pyproject.toml`, `src/difflore/core/config.py`, `src/difflore/bot/discord_bot.py`, `.env.example`, and `README.md`: Added `websockets` dependency and `difflore-bot` script entrypoint (Finding 9), configurable `difflore_api_base_url`, `bot` Compose service (`bot` profile) and `Dockerfile.bot`, and documented `/ask` + Discord bot usage in `README.md` (Finding 3).
- `tests/unit/test_llm_and_tools.py`, `tests/unit/test_agent_orchestrator.py`, `tests/integration/test_ask_service_and_memory.py`, and `tests/e2e/test_ask_api_e2e.py`: Added tests for wall-clock timeout enforcement, exact `<= max_bytes` truncation, untrusted delimiter escaping, uncited confidence clamping, mid-step cancellation, near-budget `max_tokens`/`budget_exceeded`, PRD SSE stages, cross-user conversation history 404, DB fallback tools (`read_file`, `list_repository`, `get_git_history` with `repo_dir=None`), and mocked `DiscordAskBot.run_gateway` dispatch (Findings 1–10).

### Verification Checks Run
- `.venv/bin/pytest tests -q` -> `63 passed, 1 skipped, 2 warnings in 4.41s` (exit 0; skipped test is in `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset).
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0).
- `.venv/bin/ruff format --check src tests` -> `74 files already formatted` (exit 0).
- `docker compose config -q` -> exit 0.

### Assumptions & Tradeoffs
- `docker-compose.yml` places `bot` under `profiles: ["bot"]` so `docker compose up` continues to start the core stack cleanly when `DISCORD_BOT_TOKEN` is unset, while `docker compose --profile bot up` starts the Discord Gateway bot connected to `http://api:8000`.

### Known Issues / Notes for Reviewer
- Live Ollama, live Discord Gateway, and Docker daemon execution were not run in this offline sandbox; all unit, integration, and e2e tests pass against local fakes and SQLite/in-memory Qdrant.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M04-readonly-ask-agent
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 7, 11, 12, and 13

### Completed Work
- `docker-compose.yml` and `.env.example`: Set `DIFFLORE_API_BASE_URL: http://api:8000` directly on the Compose `bot` service and commented out the local CLI override in `.env.example` so `cp .env.example .env && docker compose --profile bot up` always routes the bot container to `http://api:8000` (Finding 12).
- `src/difflore/agent/ask_service.py`: Removed `db.rollback()` on cancelled runs and committed the transaction without appending the cancelled message turn, preserving the returned `conversation_id` and any partial `ToolExecution` telemetry (Finding 11).
- `src/difflore/agent/orchestrator.py`: Added `_generate_interruptible` polling `cancel_event` every 50 ms around `self._llm.generate` and shutting down the executor with `wait=False, cancel_futures=True` on cancellation so blocking LLM calls do not stall SSE teardown (Finding 7).
- `src/difflore/tools/registry.py`: Isolated DB-backed tool execution by creating a per-call short-lived SQLAlchemy `Session` (`sessionmaker(bind=ctx.db.get_bind())`) inside the worker thread and closing it in `finally`, preventing abandoned timed-out threads from racing `ctx.db` telemetry persistence (Finding 13).
- `tests/unit/test_agent_orchestrator.py` and `tests/integration/test_ask_service_and_memory.py`: Added `test_orchestrator_blocking_llm_cancelled_promptly`, `test_ask_service_cancellation_preserves_conversation_and_telemetry`, and `test_db_backed_tool_timeout_does_not_race_caller_session`.

### Verification Checks Run
- `.venv/bin/pytest tests -q` -> `66 passed, 1 skipped, 2 warnings in 4.53s` (exit 0; skipped test is in `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset).
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0).
- `.venv/bin/ruff format --check src tests` -> `74 files already formatted` (exit 0).
- `docker compose --profile bot --env-file .env.example config | grep -A3 "DIFFLORE_API_BASE_URL"` -> `DIFFLORE_API_BASE_URL: http://api:8000` (exit 0).

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Live Ollama, live Discord Gateway, and Docker daemon execution were not run in this offline sandbox; all unit, integration, and e2e tests pass against local fakes and SQLite/in-memory Qdrant.
