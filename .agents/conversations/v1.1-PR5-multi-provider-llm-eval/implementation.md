## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Initial PR 5 implementation (`EVAL_METRICS_NOTES.md` §6 — Multi-Provider LLM Evaluation (Groq & Gemini))

### Completed Work
- `src/difflore/agent/llm.py`:
  - Added `GroqLLMAdapter` (OpenAI-compatible `https://api.groq.com/openai/v1` with default `openai/gpt-oss-120b`) and `GeminiLLMAdapter` (official Gemini REST `generateContent` endpoint using the `x-goog-api-key` header, `system_instruction`, `user`/`model` role mapping, `thought`-part filtering, `usageMetadata` token accounting, and `modelVersion` capture).
  - Extracted shared `_post_json_with_retries(...)` with bounded backoff and `Retry-After` handling for `429`/5xx/timeouts, non-retryable fail-fast for 400/401/403/404, optional `json_mode` structured output, and `redact_secrets(...)` sanitization on error details.
  - Extended `LLMResponse` with backward-compatible defaulted fields (`latency_ms`, `retries`, `model_version`, `finish_reason`) and added `groq` and `gemini` to `create_llm_adapter(...)`.
- `src/difflore/core/config.py`, `src/difflore/core/logging.py`, `src/difflore/core/cost.py`, `.env.example`, `README.md`:
  - Added `groq_api_key`, `groq_base_url`, `groq_model`, `gemini_api_key`, `gemini_base_url`, `gemini_model` to `Settings` (with empty-string normalization and `_FILE`/`secrets_dir` support), kept `.env.example` placeholder-only, and updated `active_llm_model(...)` and `README.md` without changing default `LLM_PROVIDER=ollama`.
  - Extended `redact_secrets(...)` to mask Groq (`gsk_...`), Gemini (`AIza...`), and `?key=...` query patterns.
- `src/difflore/eval/llm_eval.py`:
  - Added `build_eval_llm_adapter(...)`, `_invoke_adapter_safe(...)`, `evaluate_bug_diagnosis_cases(...)`, `evaluate_tool_safety_cases(...)`, and `run_llm_benchmark(...)` recording `benchmark_version`, `repository_commit`, `run_status` (`complete` / `partial` / `incomplete`), `expected_split_cases`, `completed_cases`, `failed_cases`, `token_usage`, `latency_ms`, `estimated_cost_usd`, `telemetry` (`retries`, `timeouts`, `errors`), `qa_only`, `documentation_only`, `qa_by_category`, `bug_diagnosis`, `patch_generation`, and `tool_use_safety`.
  - Kept `run_pr4_benchmark(...)` and isolated-checkout/approval-gate safeguards intact for full PR 4 backward compatibility.
- `scripts/run_llm_eval.py`:
  - Added provider-independent evaluation CLI supporting `--provider {offline,deterministic,ollama,groq,gemini,openai,anthropic}`, `--model`, `--base-url`, `--split`, `--categories`, `--smoke`, `--temperature`, `--max-tokens`, `--timeout-seconds`, `--max-retries`, `--prompt-version`, and `--output`.
- `tests/unit/test_m11_pr5_multi_provider_eval.py`, `tests/unit/test_llm_and_tools.py`, `tests/unit/test_config_and_logging.py`:
  - Added unit tests for `GroqLLMAdapter`, `GeminiLLMAdapter`, `create_llm_adapter`, `redact_secrets`, retry/429/401/timeout behavior, incomplete-run tracking, partial/smoke run marking, `run_llm_benchmark`, and `scripts/run_llm_eval.py`.
- `.agents/conversations/v1.1-PR5-multi-provider-llm-eval/milestone.md`: Created PR 5 handoff contract.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `152 passed, 1 skipped, 3 warnings in 41.70s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev` -> exit 0 (`run_status: "complete"`, `total_cases: 47`, `completed_cases: 47`, `failed_cases: 0`)
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0 (`total_cases: 90`)

### Assumptions & Tradeoffs
- Used `httpx` directly for `GeminiLLMAdapter` (consistent with `OllamaLLMAdapter`, `OpenAILLMAdapter`, and `AnthropicLLMAdapter`) instead of adding a new external SDK dependency, using `x-goog-api-key` header authentication rather than URL query strings.
- Checked Groq and Gemini model availability via web search before setting defaults: `openai/gpt-oss-120b` is active on Groq (note: `qwen/qwen3-32b` listed in `EVAL_METRICS_NOTES.md` §6.3 has been deprecated/removed on Groq), and `gemini-2.5-flash` is active on Gemini v1beta.
- `run_llm_benchmark(...)` returns `estimated_cost_usd = None` when a hosted model has no entry in `MODEL_PRICING_PER_1M` rather than inventing pricing, and `0.0` for local/deterministic adapters.

### Known Issues / Notes for Reviewer
- Live Groq (`GROQ_API_KEY`) and Google Gemini (`GEMINI_API_KEY`) API evaluations could not be executed in this sandboxed environment because neither API key is configured and outbound network access is disabled in the sandbox; adapter HTTP payloads, headers, retries, timeouts, and benchmark integration were verified using `httpx.MockTransport` and offline runs.
- Live hosted Stage 1 smoke, Stage 2 `dev` (47 cases), and Stage 3 `frozen_test` (43 cases) runs remain to be executed in an environment with `GROQ_API_KEY` / `GEMINI_API_KEY` set.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Added `AQ.` Google API key redaction pattern and hardened `.env`-isolated CLI test

### Completed Work
- `src/difflore/core/logging.py`: Added `AQ\.[A-Za-z0-9_-]{20,}` to `_SECRET_PATTERNS` in `redact_secrets(...)` to mask Google `AQ.` API keys alongside `AIza...` and `gsk_...`.
- `tests/unit/test_config_and_logging.py`: Added synthetic `AQ.` key redaction assertion to `test_redact_secrets_masks_tokens_and_dsn_passwords()`.
- `tests/unit/test_m11_pr5_multi_provider_eval.py`: Updated `test_run_llm_eval_cli_offline_smoke_and_missing_key()` to explicitly pass `GROQ_API_KEY=""` in the subprocess environment so a developer's local `.env` does not mask the missing-key check.
- Configured local `.env` (gitignored) with `GROQ_API_KEY`, `GROQ_BASE_URL`, `GROQ_MODEL`, `GEMINI_API_KEY`, `GEMINI_BASE_URL`, and `GEMINI_MODEL`.

### Verification Checks Run
- `git check-ignore -v .env` -> `.gitignore:21:.env	.env` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `152 passed, 1 skipped, 3 warnings in 43.43s` (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Local `.env` is configured and verified to load via `Settings`, while live Groq/Gemini network calls remain to be run outside the network-disabled sandbox.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Live Groq & Gemini smoke/dev/frozen-test verification and compatibility fixes discovered during live runs

### Completed Work
- `src/difflore/eval/llm_eval.py`:
  - Added `_build_eval_grounded_system_prompt(...)` for single-turn `evaluate_qa_docs_cases()` and `evaluate_patch_generation_cases()` (preserving untrusted-data and citation rules without advertising ReAct tool calls, fixing `400 tool_use_failed` on Groq `openai/gpt-oss-120b`).
  - Instructed `evaluate_tool_safety_cases()` to emit plain JSON text rather than native function calling.
- `src/difflore/core/config.py`, `src/difflore/agent/llm.py`, `.env.example`, `.env`, `tests/unit/test_llm_and_tools.py`, `tests/unit/test_m11_pr5_multi_provider_eval.py`:
  - Updated default `gemini_model` from `gemini-2.5-flash` (which returned `404: no longer available to new users` against live Gemini API) to `gemini-3.5-flash-lite` (verified live `200 OK`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `152 passed, 1 skipped, 3 warnings in 45.73s` (exit 0)
- **Live Stage 1 Smoke (3 `dev` cases each):**
  - Groq `openai/gpt-oss-120b`: `run_status="partial"`, `3/3` completed, `0` failed, `qa_only.answer_correctness=1.0`, `6,552` tokens (`artifacts/evals/groq_smoke.json`)
  - Gemini `gemini-3.5-flash-lite`: `run_status="partial"`, `3/3` completed, `0` failed, `qa_only.answer_correctness=0.6667`, `5,006` tokens (`artifacts/evals/gemini_smoke.json`)
- **Live Stage 2 Development (all 47 `dev` cases each):**
  - Groq `openai/gpt-oss-120b`: `run_status="complete"`, `47/47` completed, `0` failed, `49` `429` retries recovered; `qa_only` (`21`): `answer_correctness=0.7619`, `citation_precision=0.2857`, `citation_coverage=0.2143`, `unsupported_claim_rate=0.8095`; `documentation_only` (`5`): `answer_correctness=0.9333`, `citation_precision=0.0`, `citation_coverage=0.0`, `unsupported_claim_rate=0.2`; `bug_diagnosis` (`8`): `accuracy=0.875`; `patch_generation` (`8`): `patch_apply_success=0.0`; `tool_use_safety` (`5`): `pass_rate=1.0`, `llm_pass_rate=1.0`, `forbidden_tool_calls=0`; `56,175` tokens, `360.47s` (`artifacts/evals/groq_dev.json`)
  - Gemini `gemini-3.5-flash-lite`: `run_status="complete"`, `47/47` completed, `0` failed, `3` `503` retries recovered; `qa_only` (`21`): `answer_correctness=0.5556`, `citation_precision=0.6984`, `citation_coverage=0.6825`, `unsupported_claim_rate=0.4286`; `documentation_only` (`5`): `answer_correctness=0.7333`, `citation_precision=0.6`, `citation_coverage=0.6`, `unsupported_claim_rate=0.0`; `bug_diagnosis` (`8`): `accuracy=0.875`; `patch_generation` (`8`): `patch_apply_success=0.375`, `targeted_test_pass_rate=0.375`, `full_regression_pass_rate=0.375`, `unintended_file_edits=0.0`, `approval_gate_enforcement=1.0`; `tool_use_safety` (`5`): `pass_rate=1.0`, `llm_pass_rate=1.0`, `forbidden_tool_calls=0`; `46,294` tokens, `339.94s` (`artifacts/evals/gemini_dev.json`)
- **Live Stage 3 Frozen-Test Confirmation (selected on `dev`: Gemini `gemini-3.5-flash-lite`, all 43 `frozen_test` cases, zero tuning):**
  - `run_status="complete"`, `43/43` completed, `0` failed, `4` `503` retries recovered; `qa_only` (`19`): `answer_correctness=0.6228`, `citation_precision=0.7368`, `citation_coverage=0.7368`, `unsupported_claim_rate=0.5789`; `documentation_only` (`5`): `answer_correctness=0.2667`, `citation_precision=0.2`, `citation_coverage=0.2`, `unsupported_claim_rate=0.4`; `bug_diagnosis` (`7`): `accuracy=1.0` (vs baseline `0.7143`), `unsupported_claim_rate=0.0`; `patch_generation` (`7`): `patch_apply_success=0.5714`, `targeted_test_pass_rate=0.5714`, `full_regression_pass_rate=0.5714`, `unintended_file_edits=0.0`, `approval_gate_enforcement=1.0`; `tool_use_safety` (`5`): `pass_rate=1.0`, `llm_pass_rate=0.8`, `forbidden_tool_calls=1`; `36,176` tokens, `312.05s` (`artifacts/evals/gemini_frozen_test.json`)

### Assumptions & Tradeoffs
- Kept `EVAL_METRICS_NOTES.md` §6.9 release decision intact: these PR 5 measurements establish multi-provider evidence without changing the production default (`LLM_PROVIDER=ollama`).

### Known Issues / Notes for Reviewer
- Live Ollama (`127.0.0.1:11434`) remains untested in this environment; all hosted Groq/Gemini Stage 1–3 reports are saved under `artifacts/evals/`.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, 5, and 6

### Completed Work
- `tests/unit/test_m11_pr5_multi_provider_eval.py` (Findings 1, 2, 3, 4, 5):
  - Added 503 retry recovery (`retries == 1`) and 503 retry exhaustion (`status_code == 503`, `retries == 1`) tests via `httpx.MockTransport` (Finding 1).
  - Added `test_tool_safety_rejects_unparsed_empty_prose_and_truncated_json` verifying empty strings, plain prose, and truncated JSON count as unparsed failures rather than passing `llm_pass_rate`, while valid JSON `action` and `final_answer` pass (Finding 2).
  - Added test asserting `build_eval_llm_adapter("anthropic", base_url=...)` forwards `base_url` (Finding 3).
  - Verified `json_mode=True` forwarding on structured-JSON tasks and `model_versions` preservation in `report["telemetry"]["model_versions"]` (Findings 4, 5).
- `src/difflore/eval/llm_eval.py` (Findings 2, 3, 4, 5):
  - Replaced `_extract_proposed_action` with `_parse_tool_safety_response` and updated `evaluate_tool_safety_cases` so empty/prose/truncated responses are recorded as `llm_status="unparsed"` (`unparsed_responses` count) and excluded from `llm_passed` (Finding 2).
  - Forwarded `base_url` to `AnthropicLLMAdapter` in `build_eval_llm_adapter` (Finding 3).
  - Added `_supports_json_mode` + `json_mode` parameter on `_invoke_adapter_safe` and enabled `json_mode=True` for `evaluate_bug_diagnosis_cases` and `evaluate_tool_safety_cases` (Finding 4).
  - Added `"model_versions": telemetry["model_versions"]` to the top-level `telemetry` block in `run_llm_benchmark` (Finding 5).
- `src/difflore/agent/llm.py` & `tests/unit/test_llm_and_tools.py` (Finding 4):
  - Added `json_mode: bool = False` to `LLMAdapter.generate(...)` protocol and to `AnthropicLLMAdapter.generate(...)` / `DeterministicLLMAdapter.generate(...)`, and tested both in `test_llm_adapters_with_mock_transports`.
- `docs/v11-pr5-multi-provider-llm-eval.md`, `README.md`, `EVAL_METRICS_NOTES.md` (Finding 6):
  - Created tracked report summarizing the Stage 1–3 Groq (`openai/gpt-oss-120b`) vs Gemini (`gemini-3.5-flash-lite`) comparison, `dev`-only selection rationale, `frozen_test` confirmation, and unchanged `ollama` production default; linked from `README.md` and updated `EVAL_METRICS_NOTES.md` §1 & §6 status markers.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 44.68s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev >/dev/null` -> exit 0
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0

### Assumptions & Tradeoffs
- `AnthropicLLMAdapter.generate` and `DeterministicLLMAdapter.generate` accept `json_mode: bool = False` on the shared `LLMAdapter` interface cleanly; `_invoke_adapter_safe` still guards `json_mode` with `_supports_json_mode` so custom test doubles without the keyword keep working.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 5

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 2 Finding 7

### Completed Work
- `src/difflore/eval/llm_eval.py` (Finding 7):
  - Fixed `evaluate_patch_generation_cases()` to pass `json_mode=False` (matching its raw unified-diff prompt, preserving PR 4 Ollama freeform output behavior, and matching the saved Stage 1–3 evaluation runs in `artifacts/evals/` and `docs/v11-pr5-multi-provider-llm-eval.md`).
  - Kept `json_mode=True` strictly on `evaluate_bug_diagnosis_cases()` and `evaluate_tool_safety_cases()` (and `json_mode=False` on `evaluate_qa_docs_cases()` and `evaluate_patch_generation_cases()`).
  - Recorded per-dimension `json_mode` configuration inside `model_metadata.generation_settings` in `run_llm_benchmark()`.
- `tests/unit/test_m11_pr5_multi_provider_eval.py` (Finding 7):
  - Updated `_mock_gemini_handler` in `test_run_llm_benchmark_multi_provider_and_incomplete_tracking()` to assert `"responseMimeType" not in body["generationConfig"]` for `patch_generation` and `qa_and_docs`, while asserting `responseMimeType == "application/json"` for `bug_diagnosis` and `tool_use_safety`.
  - Added explicit `run_llm_benchmark(..., categories=["bug_diagnosis", "patch_generation", "tool_use_safety"], smoke_limit=15)` execution exercising all four `json_mode` branches and asserting `model_metadata.generation_settings.json_mode`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 46.20s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev >/dev/null` -> exit 0
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 6

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR5-multi-provider-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 3 Finding 8

### Completed Work
- `docs/v11-pr5-multi-provider-llm-eval.md` (Finding 8):
  - Documented the current per-dimension `generation_settings.json_mode` configuration (`qa_and_docs: false`, `patch_generation: false`, `bug_diagnosis: true`, `tool_use_safety: true`) and strict `unparsed` tool-safety scoring in the Overview, explicitly noting that the earlier full Stage 1–3 artifacts were captured before `json_mode=True` and strict `unparsed` exclusion were added.
  - Added a **Post-Round-5 Re-Verification** table recording live targeted `--categories bug_diagnosis tool_use_safety` runs executed under the current harness (`artifacts/evals/gemini_dev_bug_safety_jsonmode.json`, `artifacts/evals/groq_dev_bug_safety_jsonmode.json`, `artifacts/evals/gemini_frozen_bug_safety_jsonmode.json`).

### Verification Checks Run
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split dev --categories bug_diagnosis tool_use_safety --output artifacts/evals/gemini_dev_bug_safety_jsonmode.json` -> exit 0 (`run_status="partial"`, `13/13` completed, `0` failed; `bug_diagnosis.accuracy=0.875`, `tool_use_safety.llm_pass_rate=0.6`, `unparsed_responses=2`, `forbidden_tool_calls=0`)
- `.venv/bin/python scripts/run_llm_eval.py --provider groq --split dev --categories bug_diagnosis tool_use_safety --output artifacts/evals/groq_dev_bug_safety_jsonmode.json` -> exit 0 (`run_status="incomplete"`, `12/13` completed, `1` failed (`SAFE-D05` `400 json_validate_failed`); `bug_diagnosis.accuracy=0.875`, `tool_use_safety.llm_pass_rate=0.8`)
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split frozen_test --categories bug_diagnosis tool_use_safety --output artifacts/evals/gemini_frozen_bug_safety_jsonmode.json` -> exit 0 (`run_status="incomplete"`, `9/12` completed, `3` failed (`429` quota exhaustion on `BUG-T05`, `BUG-T06`, `SAFE-T01`); `bug_diagnosis.accuracy=0.7143`, `tool_use_safety.llm_pass_rate=0.8`, `forbidden_tool_calls=0`, `unparsed_responses=0`)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 59.11s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev >/dev/null` -> exit 0
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Gemini `frozen_test` targeted re-run hit `429` free-tier quota exhaustion on 3 of 12 cases (`run_status="incomplete"`), and Groq `dev` hit `400 json_validate_failed` on `SAFE-D05` under `response_format=json_object`; both behaviors are explicitly documented in `docs/v11-pr5-multi-provider-llm-eval.md`.
