## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.3-PR1-langchain-langgraph-cutover
- **Scope / Findings Addressed:** Initial Option C cutover replacing concrete HTTP LLM adapters, embedding adapters, and the custom ReAct loop with LangChain (`BaseChatModel` / `Embeddings`) and LangGraph (`StateGraph`).

### Completed Work
- `pyproject.toml`: Added `langchain-anthropic>=1.0,<2.0`, `langchain-core>=1.0,<2.0`, `langchain-google-genai>=4.0,<5.0`, `langchain-groq>=1.0,<2.0`, `langchain-huggingface>=1.0,<2.0`, `langchain-ollama>=1.0,<2.0`, `langchain-openai>=1.0,<2.0`, and `langgraph>=1.0,<2.0` to `[project].dependencies` while keeping `sentence-transformers` under `[project.optional-dependencies].ml`. Installed `.[dev,ml]` into `.venv`.
- `src/difflore/agent/llm.py`: Added `LangChainChatModelAdapter` (converting `LLMMessage` to LangChain messages, normalizing text across string/thinking blocks, reading `usage_metadata`/`response_metadata` tokens, handling bounded retries on timeouts/429/5xx/transport errors with `Retry-After` and `redact_secrets` -> `ServiceUnavailableError`), and backed `OllamaLLMAdapter` (`ChatOllama`), `OpenAILLMAdapter` (`ChatOpenAI`), `GroqLLMAdapter` (`ChatGroq`), `GeminiLLMAdapter` (`ChatGoogleGenerativeAI`), and `AnthropicLLMAdapter` (`ChatAnthropic` + `httpx2` transport bridge for `httpx.Client` test mocks) while preserving `LLMAdapter`, `DeterministicLLMAdapter`, `create_llm_adapter()`, `supports_json_mode()`, `extract_json_dict()`, and `json_mode=True`.
- `src/difflore/rag/embeddings.py`: Added `LangChainEmbeddingAdapter` wrapping LangChain `Embeddings` backends with lazy initialization and dimension validation (`_validate_dimensions`), backing `SentenceTransformersEmbeddingAdapter` (`HuggingFaceEmbeddings`, lazily imported so missing `sentence_transformers` still raises `ServiceUnavailableError`), `OllamaEmbeddingAdapter` (`OllamaEmbeddings`), and `OpenAIEmbeddingAdapter` (`OpenAIEmbeddings` with `check_embedding_ctx_length=False` so offline callers/tests do not hit external `tiktoken` endpoints) while preserving `BGE_QUERY_INSTRUCTION`, `query_prefix`/`document_prefix`, immutable `revision` forwarding, `HashEmbeddingAdapter`, `CachedEmbeddingAdapter`, and `create_embedding_adapter()`.
- `src/difflore/agent/orchestrator.py`: Rewrote `ReadOnlyAgentOrchestrator` execution over a compiled LangGraph `StateGraph` (`seed_retrieval` -> `reason_step` -> conditional edge `execute_tool` / `finalize`, looping `execute_tool` -> `reason_step`) preserving `AgentState`, `AgentStreamEvent` SSE telemetry, `build_system_prompt()`, `<untrusted_repository_data>` isolation, `max_steps`, `token_budget`, `cancel_event`, and `ReadOnlyToolRegistry.execute()`.
- `tests/unit/test_llm_and_tools.py`: Updated provider mock HTTP payloads for official LangChain SDK schema validation (`ollama`, `openai`, `anthropic`, `groq`, `gemini` camelCase `systemInstruction`), and added `test_langchain_chat_model_adapter_with_fake_list_model`.
- `tests/unit/test_m11_pr5_multi_provider_eval.py`: Updated mock Groq/Ollama JSON responses to match official SDK schema (`role: "assistant"`, `done: True`) and `ChatGroq` normalized `model_name` metadata.
- `tests/unit/test_embeddings_and_retrieval.py`: Updated `test_ollama_adapter_raises_on_dimension_mismatch` to inject a mock transport into `OllamaEmbeddingAdapter` (`OllamaEmbeddings`) and also cover `LangChainEmbeddingAdapter` with a custom `Embeddings` subclass.
- `tests/unit/test_m11_retrieval_experiment.py`: Updated `_FakeSentenceTransformer.encode` in `test_sentence_transformers_adapter_forwards_immutable_revision_to_model` to accept `HuggingFaceEmbeddings` kwargs and return numpy arrays, and assert `cache_folder=None` alongside `revision`.
- `tests/unit/test_agent_orchestrator.py`: Added `test_orchestrator_langgraph_with_langchain_chat_model` exercising `ReadOnlyAgentOrchestrator` (`StateGraph` nodes + `FakeListChatModel` via `LangChainChatModelAdapter`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev` -> `run_status="complete"`, `completed_cases=47`, `failed_cases=0` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> completed offline dev + frozen confirmation cleanly (exit 0)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> completed offline reranker confirmation cleanly (exit 0)
- `.venv/bin/pytest -q` -> `173 passed, 1 skipped, 6 warnings in 98.73s` (`tests/e2e/test_docker_compose_live.py` skipped without live Docker stack) (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split dev --smoke 3` -> `run_status="partial"`, `completed_cases=3`, `failed_cases=0`, `answer_correctness=1.0`, `citation_precision=1.0`, `unsupported_claim_rate=0.0`, `total_tokens=5191` against live Gemini API via `ChatGoogleGenerativeAI` (exit 0)

### Assumptions & Tradeoffs
- `ChatAnthropic` uses the Anthropic v2 SDK (`httpx2` internally), so passing a standard `httpx.Client` to `AnthropicLLMAdapter(..., client=...)` bridges via `_HttpxToHttpx2Transport` while production calls instantiate native `ChatAnthropic`.
- Provider SDK internal retries (`max_retries=0`) are disabled where supported so `LangChainChatModelAdapter` manages bounded retries, `Retry-After` headers, and exact `retries`/`error_type` telemetry uniformly across all providers (including `ChatOllama`).
- `OpenAIEmbeddings` sets `check_embedding_ctx_length=False` to prevent runtime `tiktoken` network fetches in offline/sandboxed environments.

### Known Issues / Notes for Reviewer
- `test_docker_compose_live` was skipped (requires running Docker Compose services); Dockerfiles install `.` from `pyproject.toml`, so container rebuilds will pull the new LangChain/LangGraph packages.
- Only branch creation and code/test/handoff edits were performed on `feat/v1.3-pr1-langchain-langgraph`; nothing has been committed or pushed yet pending review.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.3-PR1-langchain-langgraph-cutover
- **Scope / Findings Addressed:** Addresses Review Round 1 Open Findings 1, 2, and 3.

### Completed Work
- `src/difflore/agent/llm.py`:
  - **Finding 1 (`httpx2` decoupling):** Removed the module-level `import httpx2` dependency. Updated `_classify_provider_error()` to inspect exception MRO class names safely without importing `httpx2`, and replaced `_HttpxToHttpx2Transport` with `_build_anthropic_http_client()` which imports `httpx2` lazily only when an `httpx.Client` test/mock client is injected (and falls back directly to `client` if `httpx2` is absent).
  - **Finding 2 (Groq served model telemetry):** Added `_TelemetryChatGroq(ChatGroq)` overriding `_create_chat_result()` to record the response payload's served `model` field (`response.get("model")` / `getattr(response, "model", None)`) in `llm_output["model_name"]` so `LLMResponse.model_version` preserves served model identifiers from Groq API responses.
- `tests/unit/test_m11_pr5_multi_provider_eval.py`:
  - Restored `"model": "openai/gpt-oss-120b-2026"` in the Groq retry mock response and restored `assert res.model_version == "openai/gpt-oss-120b-2026"` to verify served-model telemetry end-to-end.
- `tests/unit/test_llm_and_tools.py`:
  - **Finding 3 (Anthropic wire header pinning):** Replaced the either/or auth header check in `test_llm_adapters_with_mock_transports` with exact assertions for the installed Anthropic SDK wire format (`assert request.headers["authorization"] == "Bearer ant-test"` and `assert "x-api-key" not in request.headers`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `173 passed, 1 skipped, 6 warnings in 102.51s` (exit 0)

### Assumptions & Tradeoffs
- None; `_TelemetryChatGroq` inherits all standard `ChatGroq` behavior and only overrides `_create_chat_result` to retain the response's served `model` string instead of overwriting it with the configured alias.

### Known Issues / Notes for Reviewer
- None.
