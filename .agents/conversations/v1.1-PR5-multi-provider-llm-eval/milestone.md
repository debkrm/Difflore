# PR 5 — Multi-Provider LLM Evaluation (Groq & Gemini) (`EVAL_METRICS_NOTES.md` v1.1 §6)

## Goal
Extend the PR 4 evaluation harness and runner to support hosted LLM providers (**Groq** and **Google Gemini**) alongside the local **Ollama** baseline under a provider-independent interface, holding benchmark cases, prompts, scoring, patch isolation, and safety gates constant.

## Work Items
1. **Provider Adapters & Secret Hygiene (`src/difflore/agent/llm.py`, `src/difflore/core/config.py`, `src/difflore/core/logging.py`, `.env.example`)**
   - Implement `GroqLLMAdapter` (OpenAI-compatible endpoint) and `GeminiLLMAdapter` (official Gemini REST API using `x-goog-api-key` header) behind the `LLMAdapter` protocol, plus `create_llm_adapter()` support.
   - Normalize request/response formats, system/user prompts, model metadata (`model_version`, `finish_reason`), token usage, latency, timeout handling, bounded retry/rate-limit behavior, provider error reporting, and optional structured output (`json_mode`).
   - Read API keys from environment variables / `Settings` / `_FILE` / `secrets_dir` (`GROQ_API_KEY`, `GEMINI_API_KEY`); keep `.env.example` placeholder-only and redact Groq/Gemini key patterns in logs/errors/reports.
2. **Provider-Independent Evaluation Harness (`src/difflore/eval/llm_eval.py`)**
   - Reuse the 90-case `m11_benchmark_90.json` benchmark (`dev=47`, `frozen_test=43`), isolated patch checkouts, approval gates, and Q&A/Docs metrics.
   - Capture per-run metadata (`provider`, `model_name`, `model_version`, `prompt_version`, `benchmark_version`, `repository_commit`, `split`, `generation_settings`), token usage, latency, estimated cost (when available), errors, retries, timeouts, and incomplete-run status (`run_status: "complete" | "incomplete"`) without silently dropping failed cases.
   - Support Repository Q&A, Documentation, Bug Diagnosis, Patch Generation, and Tool-Use Safety evaluation dimensions consistently across providers.
3. **Provider-Independent Runner & Docs (`scripts/run_llm_eval.py`, `scripts/run_pr4_llm_eval.py`, `README.md`)**
   - Provide `scripts/run_llm_eval.py` supporting `--provider` (`offline`, `ollama`, `groq`, `gemini`, `openai`, `anthropic`), `--model`, `--split`, `--smoke`, generation settings, timeout/retry flags, and JSON report output (`--output`).
   - Keep `scripts/run_pr4_llm_eval.py` and PR 4 offline regression checks backward compatible.
   - Update configuration/environment documentation without changing production default providers.
4. **Unit Tests (`tests/unit/test_m11_pr5_multi_provider_eval.py`, `tests/unit/test_llm_and_tools.py`, `tests/unit/test_config_and_logging.py`)**
   - Test `GroqLLMAdapter` and `GeminiLLMAdapter` with `httpx.MockTransport` (auth headers, system instructions, token accounting, retries on 429/5xx, timeout handling, structured output, secret redaction).
   - Test incomplete-run tracking when a provider fails mid-run, report metadata completeness, cost estimation, and CLI runner offline/smoke flows.

## Verification Commands
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all`
