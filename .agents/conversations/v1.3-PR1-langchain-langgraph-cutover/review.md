## Review Round 1

Status: APPROVED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (Freebuff coding agent)

### Milestone Gate Check
- Work item 1 — Dependencies (`pyproject.toml`, `.venv`): PASS — `langchain-*`, `langgraph` added to `[project].dependencies`; `sentence-transformers` remains in `[project.optional-dependencies].ml`; `.venv` has all packages installed and `pip check` reports no broken requirements.
- Work item 2 — LangChain LLM adapters (`src/difflore/agent/llm.py`): PASS — All five providers are backed by `BaseChatModel` via `LangChainChatModelAdapter`; `LLMAdapter`, `LLMMessage`, `LLMResponse`, `DeterministicLLMAdapter`, `create_llm_adapter()`, `supports_json_mode()`, `extract_json_dict()`, `json_mode`, bounded retry + `ServiceUnavailableError` + `redact_secrets`, and token accounting are intact. (Consumed-model telemetry for Groq regressed — see Finding 2, Minor.)
- Work item 3 — LangChain embedding adapters (`src/difflore/rag/embeddings.py`): PASS — `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, and `OpenAIEmbeddingAdapter` are backed by LangChain `Embeddings` via `LangChainEmbeddingAdapter`; `HashEmbeddingAdapter`, `CachedEmbeddingAdapter`, `BGE_QUERY_INSTRUCTION`, query/document prefix separation, revision forwarding, dimension validation, and lazy `sentence-transformers` error handling are preserved. Verified by blocking `sentence_transformers` import in a subprocess: module import succeeds and embedding call raises `ServiceUnavailableError` ("sentence-transformers is not installed...").
- Work item 4 — LangGraph orchestrator (`src/difflore/agent/orchestrator.py`): PASS — `ReadOnlyAgentOrchestrator.run()` uses a compiled `StateGraph` (`seed_retrieval` -> `reason_step` -> conditional `execute_tool`/`finalize`); `AgentState`, `AgentResult` payload, SSE events (`status`, `plan`, `tool_call`, `observation`, `final`), `build_system_prompt()`, `<untrusted_repository_data>` wrapping, `ReadOnlyToolRegistry.execute()`, `max_steps`, `token_budget`, and `cancel_event` paths are preserved. Node names differ from the milestone text (`seed_retrieval` instead of `init_retrieval`); behavior matches the old loop, including `max_steps_exceeded` status handling.
- Work item 5 — Tests & verification: PASS — Existing mock payloads updated to real SDK schemas; new tests cover `LangChainChatModelAdapter` with `FakeListChatModel`, `LangChainEmbeddingAdapter` with a fake `Embeddings`, and the LangGraph orchestrator. No existing test assertions were deleted; one assertion was relaxed (see Finding 3, Nit).
- Scope / guardrails: PASS — No mutating tools, no deferred surfaces, no secrets committed, changes limited to the 9 expected files.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `173 passed, 1 skipped, 6 warnings in 90.16s` (exit 0); the skipped test is `tests/e2e/test_docker_compose_live.py` (requires live Docker stack)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev` -> exit 0; `"run_status": "complete"`, `"completed_cases": 47`, `"failed_cases": 0`
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0; report JSON written cleanly
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> exit 0; report JSON written cleanly
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split dev --smoke 3` -> exit 0; `"run_status": "partial"`, `"completed_cases": 3`, `"failed_cases": 0`, `answer_correctness=1.0`, `citation_precision=1.0`, `unsupported_claim_rate=0.0`, `total_tokens=5355` (live Gemini call through `ChatGoogleGenerativeAI`)
- `.venv/bin/pip check` -> `No broken requirements found.`
- Extra probes (in-memory mock transports, no project files changed): `ChatGoogleGenerativeAI` with stripped base URL requests `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent`; `ChatAnthropic` (SDK 2.25.0) sends `Authorization: Bearer <key>` rather than `x-api-key`.

### Prior Findings Status
None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/agent/llm.py:14

`llm.py` imports `httpx2` at module import time, but `httpx2` is not declared in `[project].dependencies`. It is only present because the installed `anthropic` SDK (2.25.0) depends on it. A future `anthropic` release that drops `httpx2`, or an environment resolving an older `anthropic`, would make `difflore.agent.llm` unimportable.

Expected:
- Direct imports should come from declared dependencies. Add `httpx2` to `[project].dependencies`, or import it lazily / guard the Anthropic test-client bridge so missing `httpx2` does not break module import.

Evidence:
- `src/difflore/agent/llm.py:14`: `import httpx2`
- `pyproject.toml` diff adds only `langchain-*` and `langgraph`.
- `.venv/bin/pip show anthropic` -> `Requires: anyio, docstring-parser, httpx2, jiter, opentelemetry-api, pydantic, sniffio, typing-extensions`

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/agent/llm.py:317-319; tests/unit/test_m11_pr5_multi_provider_eval.py:72

Groq `LLMResponse.model_version` no longer reports the served model string from the provider response. The previous adapter returned the response body's `model` (for example `openai/gpt-oss-120b-2026`). `ChatGroq` response metadata only exposes `model_name` = the configured model, so `LangChainChatModelAdapter` now reports the requested alias. The test mock's response `model` was also changed to `openai/gpt-oss-120b` and the assertion updated, which hides the change.

Expected:
- Milestone item 2 requires preserving `response_metadata` accounting. Evaluation telemetry (`src/difflore/eval/llm_eval.py`, `model_versions`) records `model_version`; Groq runs should still report the served model where the provider supplies it, or the limitation should be documented.

Evidence:
- Probe with mock transport returning `"model": "served-model-2026"`:
  - `ChatOpenAI` `response_metadata['model_name'] == 'served-model-2026'` (served version kept).
  - `ChatGroq` `response_metadata['model_name'] == 'openai/gpt-oss-120b'` (requested model; served value not exposed).
- Test diff changed mock `"model": "openai/gpt-oss-120b-2026"` to `"openai/gpt-oss-120b"` and assertion `res.model_version == "openai/gpt-oss-120b"`.

## Finding 3

Severity: Nit
Status: Open
Location: tests/unit/test_llm_and_tools.py:97-101

The Anthropic mock-transport test was relaxed from asserting the exact `x-api-key` header to accepting either `x-api-key` or `Authorization: Bearer`. This is caused by Anthropic SDK 2.25.0 sending `Authorization: Bearer <key>`; I confirmed that the request carries `Bearer ant-test` and no `x-api-key`.

Expected:
- Prefer the exact header the installed SDK sends (`Authorization: Bearer ant-test`) so the test still pins the auth wire format, or assert on the SDK-appropriate header explicitly instead of an either/or check.

Evidence:
- Probe against `AnthropicLLMAdapter(api_key="ant-test", client=mock)` -> `has_xkey=False`, `has_auth=True`.

## Review Round 2

Status: APPROVED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (Freebuff coding agent)

### Milestone Gate Check
- Work item 1 — Dependencies (`pyproject.toml`, `.venv`): PASS — No dependency changes in Round 2; `pip check` reports no broken requirements.
- Work item 2 — LangChain LLM adapters (`src/difflore/agent/llm.py`): PASS — `httpx2` is no longer imported at module level; it is imported only inside `_build_anthropic_http_client()` when an injected `httpx.Client` is present. Groq served-model telemetry is restored via `_TelemetryChatGroq._create_chat_result()`. Error classification and retry behavior are unchanged.
- Work item 3 — LangChain embedding adapters (`src/difflore/rag/embeddings.py`): PASS — Unchanged in Round 2; still covered by passing tests.
- Work item 4 — LangGraph orchestrator (`src/difflore/agent/orchestrator.py`): PASS — Unchanged in Round 2; still covered by passing tests.
- Work item 5 — Tests & verification: PASS — Restored Groq served-model assertion in `test_m11_pr5_multi_provider_eval.py`; replaced the either/or Anthropic header check with exact `Authorization: Bearer ant-test` and `x-api-key` absence assertions in `test_llm_and_tools.py`.
- Scope / guardrails: PASS — Changes limited to the 3 Round 1 findings; no new scope, secrets, or mutating tools.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `173 passed, 1 skipped, 6 warnings in 105.98s` (exit 0); skipped test is `tests/e2e/test_docker_compose_live.py`
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev` -> exit 0; `run_status=complete`, `completed_cases=47`, `failed_cases=0`
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> exit 0
- `.venv/bin/pip check` -> `No broken requirements found.`
- Probe: block `httpx2` import via `builtins.__import__`, call `_build_anthropic_http_client(httpx_client)` -> returns the same client; module import has no `httpx2` global; `_build_anthropic_http_client(None)` -> `None`; with `httpx2` present -> returns an `httpx2.Client` bridge.
- Probe: `GroqLLMAdapter` with mock transport returning `"model": "served-model-2026"` -> `LLMResponse.model_version == "served-model-2026"` (`content=ok`, `prompt_tokens=3`, `completion_tokens=2`).
- Probe: MRO names of `httpx2.ConnectError`, `ReadTimeout`, `RemoteProtocolError` all include `TransportError`/`TimeoutException`, so `_classify_provider_error()` still detects transport and timeout errors without importing `httpx2`.

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `llm.py` no longer imports `httpx2` at module scope (only a local import inside `_build_anthropic_http_client()` with a fallback when absent). Verified with the import-blocking probe.
- Finding 2 (from Round 1): Resolved — `_TelemetryChatGroq._create_chat_result()` writes the served `model` into `llm_output["model_name"]`; probe and restored test `test_provider_retry_rate_limit_timeout_and_secret_safety` assert `res.model_version == "openai/gpt-oss-120b-2026"`.
- Finding 3 (from Round 1): Resolved — `tests/unit/test_llm_and_tools.py` now asserts `request.headers["authorization"] == "Bearer ant-test"` and `"x-api-key" not in request.headers`.

### Findings
No open findings.
