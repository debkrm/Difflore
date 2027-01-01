# v1.3 PR 1 — Full LangChain + LangGraph Cutover (Option C)

## Goal
Replace Difflore's hand-rolled HTTP LLM adapters, embedding adapters, and custom `ReadOnlyAgentOrchestrator` reasoning loop with **LangChain** (`BaseChatModel` / `Embeddings`) and **LangGraph** (`StateGraph`) while preserving all public contracts, security boundaries (`<untrusted_repository_data>`, read-only `/ask`, `redact_secrets`, `ActionApproval`), SSE streaming events, and test/eval parity.

## Work Items
1. **Dependencies (`pyproject.toml`, `.venv`)**
   - Add `langchain-core`, `langgraph`, `langchain-ollama`, `langchain-openai`, `langchain-anthropic`, `langchain-groq`, `langchain-google-genai`, and `langchain-huggingface` to `[project].dependencies` while keeping `sentence-transformers` in optional `[project.optional-dependencies].ml`.
   - Install `.[dev,ml]` into `.venv` cleanly.
2. **LangChain LLM Adapters (`src/difflore/agent/llm.py`)**
   - Back `OllamaLLMAdapter`, `OpenAILLMAdapter`, `GroqLLMAdapter`, `GeminiLLMAdapter`, and `AnthropicLLMAdapter` with LangChain `BaseChatModel` implementations (`ChatOllama`, `ChatOpenAI`, `ChatGroq`, `ChatGoogleGenerativeAI`, `ChatAnthropic`) via a shared `LangChainChatModelAdapter`.
   - Preserve `LLMAdapter`, `LLMMessage`, `LLMResponse`, `DeterministicLLMAdapter`, `create_llm_adapter()`, `supports_json_mode()`, `extract_json_dict()`, `json_mode=True`, transient retry + `ServiceUnavailableError` mapping with `redact_secrets`, and `usage_metadata`/`response_metadata` token accounting.
3. **LangChain Embedding Adapters (`src/difflore/rag/embeddings.py`)**
   - Back `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, and `OpenAIEmbeddingAdapter` with LangChain `Embeddings` implementations (`HuggingFaceEmbeddings`, `OllamaEmbeddings`, `OpenAIEmbeddings`) via a shared `LangChainEmbeddingAdapter`.
   - Preserve `EmbeddingAdapter`, `HashEmbeddingAdapter`, `CachedEmbeddingAdapter`, `BGE_QUERY_INSTRUCTION`, `embed_query()`/`embed_documents()` prefix separation, immutable `revision` forwarding, vector dimension validation, and lazy `sentence-transformers` dependency error handling (`ServiceUnavailableError`).
4. **LangGraph Agent Orchestrator (`src/difflore/agent/orchestrator.py`)**
   - Rewrite `ReadOnlyAgentOrchestrator.run()` as a compiled LangGraph `StateGraph` (`init_retrieval` -> `reason_step` -> `execute_tool` -> `finalize`) with conditional edges for `final_answer`, plain-text fallback, `cancel_event`, `token_budget`, and `max_steps`.
   - Preserve exact `AgentState`, `AgentResult` fields, `AgentStreamEvent` SSE callbacks (`status`, `plan`, `tool_call`, `observation`, `final`), `build_system_prompt()`, `<untrusted_repository_data>` isolation, and `ReadOnlyToolRegistry.execute()`.
5. **Tests & Verification (`tests/unit/`)**
   - Update unit test mocks that assumed raw `httpx.MockTransport` or `sentence_transformers` internals to test the LangChain/LangGraph implementations cleanly, and add regression tests for the LangChain/LangGraph cutover.
   - Verify formatting, linting, full `pytest` suite, offline retrieval/LLM eval scripts, and a live hosted Gemini smoke check.

## Verification Commands
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev`
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline`
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline`
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split dev --smoke 3`
