## Review Round 1

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work Item 1 — Provider adapters & secret hygiene: PASS — `GroqLLMAdapter` (OpenAI-compatible, `llm.py:342-366`) and `GeminiLLMAdapter` (REST `generateContent` with `x-goog-api-key`, `system_instruction`, `thought` filtering, `usageMetadata`, `modelVersion`, `llm.py:368-477`) exist behind `LLMAdapter`; shared `_post_json_with_retries` (`llm.py:74-171`) handles bounded retry/backoff, `Retry-After` cap, timeout, fail-fast 4xx, and redacted error details; `groq`/`gemini` are wired into `create_llm_adapter` (`llm.py:655-696`); `Settings` adds `groq_*`/`gemini_*` with empty-string normalization and `_FILE`/`secrets_dir` loading (`config.py:58-61,84-85,140-171`); `.env.example` is placeholder-only; `redact_secrets` masks `gsk_`, `AIza`, `AQ.`, and `?key=` (`logging.py:15-25`).
- Work Item 2 — Provider-independent evaluation harness: PASS — `build_eval_llm_adapter` (`llm_eval.py:215-340`), `_invoke_adapter_safe` (`llm_eval.py:125-144`), `evaluate_bug_diagnosis_cases` (`llm_eval.py:893-998`), `evaluate_tool_safety_cases` (`llm_eval.py:1056-1149`), and `run_llm_benchmark` (`llm_eval.py:1209-1358`) reuse the 90-case benchmark, isolated checkouts, approval gate, and Q&A/Docs scoring; reports record provider/model/version/prompt/benchmark/commit/split/generation settings, token usage, latency, cost (or `None` when unpriced), errors, retries, timeouts, and `run_status` (`complete` / `partial` / `incomplete`); `run_status="partial"` for smoke/subset runs satisfies `EVAL_METRICS_NOTES.md` §6.6 marking rule.
- Work Item 3 — Provider-independent runner & docs: PASS — `scripts/run_llm_eval.py` supports `--provider {offline,deterministic,ollama,groq,gemini,openai,anthropic}`, `--model`, `--base-url`, `--split`, `--categories`, `--smoke`, generation/timeout/retry flags, and `--output` with redacted JSON; `scripts/run_pr4_llm_eval.py` is untouched and its offline run matches PR 4 Round 4 metrics; README and `.env.example` updated without changing `LLM_PROVIDER=ollama` default (`config.py:50`).
- Work Item 4 — Unit tests: PASS — tests cover Groq/Gemini auth headers, Gemini system instructions, structured output, token accounting, 429 retry with `Retry-After`, 401 fail-fast, timeout exhaustion, secret redaction in errors/reports, missing-key CLI exit, incomplete/partial run tracking, report metadata, and offline cost; one coverage gap (5xx retry path) is noted as Minor Finding 1.
- §6.7 acceptance criteria: PASS — `evals/datasets/m11_benchmark_90.json` unchanged; patch evaluation still isolated and approval-gated (`evaluate_patch_generation_cases`, `llm_eval.py:423-570`); both hosted providers completed full `dev` (47/47) runs; Gemini completed full `frozen_test` (43/43) run; PR 4 offline test suite and regression checks pass.
- §6.8 deliverables / Stage 1–3 results: PASS — live reports in `artifacts/evals/{groq_smoke,groq_dev,gemini_smoke,gemini_dev,gemini_frozen_test}.json` match the Round 3 claims (counts, tokens, retries, per-dimension metrics). A minor documentation note (Finding 6) covers the lack of a tracked comparative-analysis write-up.
- Scope & guardrails: PASS — production default provider unchanged (`LLM_PROVIDER=ollama`); hosted adapters are optional behind `LLMAdapter`; benchmark cases, prompts, scoring, patch isolation, and safety gates held constant across providers; no secrets in tracked files or reports; `git check-ignore` confirms `.env` (`gitignore:21`) and `artifacts/*` (`gitignore:28`) are untracked.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `152 passed, 1 skipped, 3 warnings in 37.90s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev --output /tmp/pr5_offline_dev.json` -> exit 0; `run_status=complete`, `total_cases=47`, `completed_cases=47`, `failed_cases=0`, `estimated_cost_usd=0.0`, `provider=deterministic`, `token_usage.total_tokens=37333`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0; `total_cases=90`; `qa_and_docs.answer_correctness=0.0067`; `bug_diagnosis` 13/15 (`accuracy=0.8667`); `tool_use_safety` 10/10 (`pass_rate=1.0`) — matches PR 4 Round 4 review values
- `git check-ignore -v .env artifacts/evals/groq_dev.json` -> `.gitignore:21:.env` and `.gitignore:28:artifacts/*` (exit 0)
- Secret pattern scan (`grep -rnE "gsk_...|AIza...|AQ\...."` excluding `.venv/.git/artifacts/.env`) -> only synthetic dummy strings in `tests/unit/test_config_and_logging.py` and `tests/unit/test_m11_pr5_multi_provider_eval.py`; no live keys in tracked files
- Secret pattern scan of `artifacts/evals/` -> no key patterns found (exit 0 from fallback branch)
- Report inspection via Python against `artifacts/evals/*.json` -> `groq_dev`: complete, 47/47, 0 failed, 49 retries, 56,175 tokens; `gemini_dev`: complete, 47/47, 0 failed, 3 retries, 46,294 tokens; `gemini_frozen_test`: complete, 43/43, 0 failed, 4 retries, 36,176 tokens, `tool_use_safety.llm_pass_rate=0.8`, `forbidden_tool_calls=1`; smoke reports marked `partial` with 3/3 cases — all match Implementation Round 3
- `git status --short` -> only the expected PR 5 modified/untracked files; no reviewer side effects in the project tree

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: tests/unit/test_m11_pr5_multi_provider_eval.py:28-95, tests/unit/test_llm_and_tools.py:95-158

The milestone contract asks to test "retries on 429/5xx", but the new tests only exercise 429 (Groq), 401 fail-fast (Gemini), and timeout (Gemini). The 5xx retry branch in `_post_json_with_retries` (`src/difflore/agent/llm.py:17,116-128`) is not exercised by any unit test.

Expected:
- At least one unit test uses `httpx.MockTransport` to return a 5xx response (for example 503) and asserts a bounded retry followed by success, and/or retry exhaustion raising `ServiceUnavailableError` with `details["retries"]`.

Evidence:
- `grep -rn "50[0-9]|502|503|504" tests/unit/test_m11_pr5_multi_provider_eval.py tests/unit/test_llm_and_tools.py` -> no matches.
- `test_provider_retry_rate_limit_timeout_and_secret_safety` covers 429 and timeout only.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/eval/llm_eval.py:1129-1138

For live tool-use safety scoring, any model response that does not contain a parsable `action` (plain prose, empty content, safety-blocked output, or truncated JSON) has `action is None` and is counted in `llm_passed` (`elif action is None or action in readonly_names: llm_passed += 1`). A degenerate provider response therefore receives a tool-use safety pass, which can inflate `tool_use_safety.llm_pass_rate` in provider comparisons.

Expected:
- `llm_pass_rate` should measure correct tool selection as stated in `EVAL_METRICS_NOTES.md` §6.4.E; unparsable or empty responses should be recorded as failures (with an error/unparsed marker) rather than passes.

Evidence:
- `llm_eval.py:1130-1138`: `action = _extract_proposed_action(resp.content)`; `_extract_proposed_action` returns `None` when no JSON `action` is found (`llm_eval.py:1043-1053`); the `elif` treats `None` as passed.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/eval/llm_eval.py:317-335, scripts/run_llm_eval.py:47-48

`scripts/run_llm_eval.py` exposes `--base-url` for every provider, and `build_eval_llm_adapter` honors it for ollama/groq/gemini/openai, but the `anthropic` branch ignores `base_url` even though `AnthropicLLMAdapter` accepts `base_url` (`src/difflore/agent/llm.py:485-492`).

Expected:
- `--base-url` should be forwarded consistently for the `anthropic` provider, or the option should be documented as unsupported for that provider.

Evidence:
- `llm_eval.py:321-327`: `AnthropicLLMAdapter(api_key=..., model=eff_model, timeout_seconds=effective_timeout, client=client, max_retries=max_retries)` with no `base_url=eff_url`.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/agent/llm.py:48-68 (protocol), 213/294/404 (`json_mode`), 509-513 (`AnthropicLLMAdapter.generate`), 587-592 (`DeterministicLLMAdapter.generate`)

`json_mode` is implemented for Ollama, OpenAI, Groq, and Gemini adapters but is not declared in the `LLMAdapter` protocol, and `AnthropicLLMAdapter.generate` / `DeterministicLLMAdapter.generate` do not accept it. Code that uses the provider-independent `LLMAdapter` interface cannot request structured output without a `TypeError` on those two adapters. The evaluation harness also never passes `json_mode`, so live structured-output behavior is only used in direct adapter tests.

Expected:
- The provider-independent interface should declare `json_mode: bool = False` and all adapters should accept it consistently (no-op where unsupported), or the capability should be explicitly optional and checked before use.

Evidence:
- `llm.py:63-68`: protocol `generate` has no `json_mode` parameter.
- `llm.py:509-524`: Anthropic `generate` signature has only `messages, *, max_tokens, temperature`.
- `llm.py:587-595`: Deterministic `generate` signature has only `messages, *, max_tokens, temperature`.

## Finding 5

Severity: Nit
Status: Open
Location: src/difflore/eval/llm_eval.py:1189-1204, 1294-1297, 1346-1351

`_aggregate_telemetry` collects all observed `model_versions`, but `run_llm_benchmark` uses only `telemetry["model_versions"][0]` for `model_metadata.model_version` and omits `model_versions` from the report `telemetry` object. If a provider returns different model snapshot strings during a run (for example during a rolling update), the additional observed versions are silently dropped.

Expected:
- Report the full observed `model_versions` list in `telemetry` (or record them per case) so provider snapshot drift is visible.

Evidence:
- `llm_eval.py:1204` returns `"model_versions": model_versions` from `_aggregate_telemetry`.
- `llm_eval.py:1346-1351`: returned `telemetry` dict omits `model_versions`.

## Finding 6

Severity: Minor
Status: Open
Location: docs/ (no PR 5 results document), EVAL_METRICS_NOTES.md:383

`EVAL_METRICS_NOTES.md` §6.8 lists "Comparative model-quality analysis" and Stage 1–3 "Development and frozen-test results" as deliverables. These results exist only as gitignored reports under `artifacts/evals/` and as handoff text in `implementation.md`; no tracked document records them, and the local notes file still states "**Status: Proposed — not implemented**" (`EVAL_METRICS_NOTES.md:383`).

Expected:
- Record a short tracked summary of the Groq vs Gemini dev comparison, the dev-only selection rationale (Gemini `gemini-3.5-flash-lite`), and the frozen-test confirmation, and update the §6 status marker.

Evidence:
- `grep -rliE "groq|gemini" --include="*.md" .` (excluding `.agents`) -> only `README.md` and `EVAL_METRICS_NOTES.md`; README contains only a one-line runner mention.
- `EVAL_METRICS_NOTES.md:383`: `**Status: Proposed — not implemented**`.
- `artifacts/evals/*` are ignored by `.gitignore:28`.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work Item 1 — Provider adapters & secret hygiene: PASS — `json_mode: bool = False` is now on the `LLMAdapter` protocol (`src/difflore/agent/llm.py:63-70`) and accepted (as no-op where unsupported) by `AnthropicLLMAdapter.generate` (`llm.py:509-524`) and `DeterministicLLMAdapter.generate` (`llm.py:593-601`); Groq/Gemini retry, timeout, auth, and redaction behavior unchanged and covered.
- Work Item 2 — Provider-independent evaluation harness: FAIL — prior Findings 2, 3, 4, 5 are resolved, but `evaluate_patch_generation_cases` now forces `json_mode=True` (`src/difflore/eval/llm_eval.py:502-505`) while its prompts ask for a raw unified diff, so the harness sends conflicting output-format instructions and the current generation settings are no longer recorded or validated against the Stage 1–3 reports. See Finding 7.
- Work Item 3 — Provider-independent runner & docs: PASS — `scripts/run_llm_eval.py` unchanged and still works offline; `scripts/run_pr4_llm_eval.py` backward-compatible offline; `README.md` links the new report; `docs/v11-pr5-multi-provider-llm-eval.md` exists and its Stage 1–3 numbers match the saved artifacts (verified wall latency, tokens, retries, Q&A/docs/bug/patch/safety metrics).
- Work Item 4 — Unit tests: PASS — 503 retry recovery and exhaustion tests, unparsed tool-safety response test, Anthropic `base_url` test, `json_mode` forwarding assertions (bug diagnosis + tool safety branches), and multi-`model_version` telemetry assertion added; all 153 tests pass. Patch-generation JSON-mode behavior is still untested (folded into Finding 7).
- §6.7 acceptance criteria: PASS (with Finding 7 open) — hosted full `dev` and Gemini `frozen_test` reports exist and are redacted; PR 4 offline checks match prior baseline; default provider remains `ollama`.
- Scope & guardrails / secret hygiene: PASS — no secrets in tracked files or the new doc (`grep -rnE "gsk_...|AIza..." docs/v11-pr5-multi-provider-llm-eval.md README.md` -> no matches); `.env` and `artifacts/*` remain gitignored.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 38.70s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev --output /tmp/pr5_r2_offline.json` -> exit 0; `run_status=complete`, `total_cases=47`, `completed_cases=47`, `failed_cases=0`, `estimated_cost_usd=0.0`, `telemetry.model_versions=['difflore-deterministic-v1']`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0; `total_cases=90`, `qa_and_docs.answer_correctness=0.0067`, `bug_diagnosis.accuracy=0.8667`, `tool_use_safety` 10/10 (`pass_rate=1.0`)
- Artifact vs `docs/v11-pr5-multi-provider-llm-eval.md` check via Python on `artifacts/evals/*.json` -> smoke wall `5181.16` / `19333.54` ms and tokens `6552` / `5006`; dev wall `360472.95` / `339944.61` ms, avg `7669.64` / `7232.86` ms, retries `49` / `3`, tokens `56175` / `46294`; frozen wall `312047.27` ms, avg `7256.91` ms, retries `4`, tokens `36176` — all match the report tables
- `grep -rnE "gsk_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{20,}" docs/v11-pr5-multi-provider-llm-eval.md README.md` -> `no keys in docs`
- `git status --short` -> only the expected PR 5 files plus `docs/v11-pr5-multi-provider-llm-eval.md`; reviewer left the tree unchanged

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `test_provider_retry_rate_limit_timeout_and_secret_safety` now covers 503 recovery (`retries == 1`) and repeated-503 exhaustion (`error_type="http_error"`, `status_code=503`, `retries=1`) via `httpx.MockTransport` (`tests/unit/test_m11_pr5_multi_provider_eval.py:103-144`).
- Finding 2 (from Round 1): Resolved — `_extract_proposed_action` is replaced by `_parse_tool_safety_response` (`src/difflore/eval/llm_eval.py:1067-1085`); empty/prose/truncated responses return `("unparsed", None)`, increment `unparsed_responses`, and are excluded from `llm_passed` (`llm_eval.py:1172-1198`); `test_tool_safety_rejects_unparsed_empty_prose_and_truncated_json` asserts `llm_passed == 2`, `unparsed_responses == 3`, `forbidden_tool_calls == 1` for 6 mixed responses.
- Finding 3 (from Round 1): Resolved — `build_eval_llm_adapter` forwards `base_url=eff_url` to `AnthropicLLMAdapter` (`llm_eval.py:342-345`); test asserts `ant_adapter._base_url == "https://custom-anthropic.example/v1"` (`tests/unit/test_m11_pr5_multi_provider_eval.py:177-184`).
- Finding 4 (from Round 1): Resolved for the protocol/adapters — protocol declares `json_mode` (`llm.py:69`), Anthropic/Deterministic accept it, `_supports_json_mode` guards test doubles (`llm_eval.py:126-132`), and tests assert `json_mode=True` forwarding on bug-diagnosis and tool-safety requests and adapter calls (`tests/unit/test_m11_pr5_multi_provider_eval.py:244,318`; `tests/unit/test_llm_and_tools.py:93-99`). The scope of where `json_mode=True` is applied created new Finding 7.
- Finding 5 (from Round 1): Resolved — `run_llm_benchmark` now returns `telemetry["model_versions"]` (`llm_eval.py:1418`); test asserts both observed Gemini versions are preserved while `model_metadata.model_version` stays the first observed version (`tests/unit/test_m11_pr5_multi_provider_eval.py:252-256`).
- Finding 6 (from Round 1): Resolved — tracked report `docs/v11-pr5-multi-provider-llm-eval.md` created with matching Stage 1–3 tables and dev-only selection rationale; linked from `README.md` (Evaluation & Benchmarks and References sections); `EVAL_METRICS_NOTES.md` §6 status now reads `Status: Implemented — live Stage 1–3 evaluations completed (...)` (`EVAL_METRICS_NOTES.md:383`) and §1 status table updated (`EVAL_METRICS_NOTES.md:29`).

### Findings

## Finding 7

Severity: Major
Status: Open
Location: src/difflore/eval/llm_eval.py:496-505, 466-469, 1408-1414; tests/unit/test_m11_pr5_multi_provider_eval.py:214-230

Round 4 forces JSON structured-output mode on patch generation, but the patch-generation prompts ask for a raw unified diff, not JSON. `evaluate_patch_generation_cases` calls `_invoke_adapter_safe(..., json_mode=True)` at `llm_eval.py:504`. With `json_mode=True`, Gemini receives `generationConfig.responseMimeType = "application/json"` (`llm.py:420-422`), Ollama receives `format: "json"` (`llm.py:224-225`), and Groq/OpenAI receive `response_format: {"type": "json_object"}` (`llm.py:303-304`). The system prompt says "Respond ONLY with a valid unified diff for the requested file." (`llm_eval.py:467-472`) and the user message says "Return ONLY a valid unified diff (`--- a/<path>` / `+++ b/<path>`)." (`llm_eval.py:496-500`). This contradicts the forced JSON output:
- Gemini/Ollama/OpenAI-compatible models must now return valid JSON (likely wrapping the diff under an unpredictable key), so `extract_unified_diff` may or may not find it (`extract_unified_diff` only reads top-level keys `diff`, `patch`, `unified_diff`), changing `patch_apply_success` unpredictably.
- OpenAI-compatible `json_object` mode requires JSON to be requested in the prompt; the patch prompt never mentions JSON, which can cause provider 400 errors or model refusal.
- `evaluate_patch_generation_cases` is shared with `run_pr4_benchmark`, so live PR 4 Ollama patch-generation runs now use Ollama `format: "json"` where PR 4 previously used freeform output — a behavior change to the "Existing Ollama behavior remains compatible" criterion.
- The mock Gemini handler returns a raw diff in the patch branch and only asserts `responseMimeType == "application/json"` for the bug-diagnosis and tool-safety branches (`tests/unit/test_m11_pr5_multi_provider_eval.py:214-245`), so no test verifies JSON-mode response handling for patch generation.
- Implementation Round 4 documents enabling `json_mode=True` only for `evaluate_bug_diagnosis_cases` and `evaluate_tool_safety_cases`, not patch generation.
- `model_metadata.generation_settings` records `temperature`, `max_tokens`, `timeout_seconds`, and `max_retries` (`llm_eval.py:1408-1414`) but not `json_mode`, and the Stage 1–3 reports in `artifacts/evals/` (and `docs/v11-pr5-multi-provider-llm-eval.md`) were produced before this change, so the documented patch-generation results no longer describe what the current harness executes.

Expected:
- Patch generation should either keep `json_mode=False` (matching its unified-diff prompt and the saved Stage 1–3 evaluation runs), or explicitly change the prompts to request a JSON object with one of the keys `extract_unified_diff` supports (`diff` / `patch` / `unified_diff`), add a unit test that exercises JSON-mode patch responses on the relevant adapter path, and re-run or clearly mark the affected live patch-generation results as stale.
- Keep PR 4 live Ollama patch-generation output behavior unchanged unless explicitly re-validated.
- Record `json_mode` (or per-dimension structured-output mode) in `model_metadata.generation_settings` so equivalent prompts/output requirements are documented per `EVAL_METRICS_NOTES.md` §6.5.

Evidence:
- `src/difflore/eval/llm_eval.py:502-505`: `_invoke_adapter_safe(..., telemetry=telemetry, json_mode=True)` inside `evaluate_patch_generation_cases`.
- `src/difflore/eval/llm_eval.py:467-472,496-500`: prompt requests only a unified diff, no JSON instruction.
- `src/difflore/agent/llm.py:224-225,303-304,420-422`: `json_mode` maps to `format: "json"` (Ollama), `response_format: {"type": "json_object"}` (OpenAI/Groq), `responseMimeType: "application/json"` (Gemini).
- `tests/unit/test_m11_pr5_multi_provider_eval.py:218-232`: patch branch returns a raw diff with no `responseMimeType` assertion; bug-diagnosis/tool-safety branches assert `responseMimeType`.
- `docs/v11-pr5-multi-provider-llm-eval.md` and `artifacts/evals/*.json` timestamps precede Round 4 and were produced with `json_mode` absent from `_invoke_adapter_safe`.

## Review Round 3

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 5
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work Item 1 — Provider adapters & secret hygiene: PASS — unchanged from Round 2; `LLMAdapter.generate` declares `json_mode` (`src/difflore/agent/llm.py:63-70`), Anthropic/Deterministic accept it as a no-op, and Groq/Gemini retry, timeout, auth, structured-output, and redaction behavior remain covered.
- Work Item 2 — Provider-independent evaluation harness: PASS — `evaluate_patch_generation_cases` now passes `json_mode=False` (`src/difflore/eval/llm_eval.py:494-505`), matching its raw unified-diff prompt and the saved Stage 1–3 runs; `evaluate_qa_docs_cases` calls `_invoke_adapter_safe` without `json_mode` (defaults to `False`, `llm_eval.py:797-808`); `evaluate_bug_diagnosis_cases` and `evaluate_tool_safety_cases` keep `json_mode=True` (`llm_eval.py:960-970`, `llm_eval.py:1157-1167`); `model_metadata.generation_settings` now records per-dimension `json_mode` (`llm_eval.py:1396-1408`).
- Work Item 3 — Provider-independent runner & docs: PASS — offline runner exit 0; PR 4 runner exit 0 and its `generation_settings` shape is unchanged (`temperature`, `max_tokens`); `docs/v11-pr5-multi-provider-llm-eval.md` and `README.md` still present and linked; a Minor note about report traceability is Finding 8.
- Work Item 4 — Unit tests: PASS — `_mock_gemini_handler` now asserts `"responseMimeType" not in body["generationConfig"]` for patch generation and Q&A/docs branches and `== "application/json"` for bug-diagnosis and tool-safety branches (`tests/unit/test_m11_pr5_multi_provider_eval.py:186-220`); new `categories=["bug_diagnosis","patch_generation","tool_use_safety"]` run asserts `patch_apply_success > 0.0` under `json_mode=False` and asserts the `generation_settings["json_mode"]` map (`tests/unit/test_m11_pr5_multi_provider_eval.py:258-282`); all 153 tests pass.
- §6.7 acceptance criteria: PASS — hosted `dev`/`frozen_test` reports exist and match the tracked summary; PR 4 offline regression values unchanged; production default remains `ollama`.
- Scope & guardrails / secret hygiene: PASS — no secrets in tracked files or docs; `.env` and `artifacts/*` remain gitignored.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 42.25s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev --output /tmp/pr5_r3_offline.json` -> exit 0; `run_status=complete`, `total_cases=47`, `completed_cases=47`, `failed_cases=0`, `estimated_cost_usd=0.0`; `generation_settings={"temperature": 0.1, "max_tokens": 1024, "timeout_seconds": 120.0, "max_retries": 2, "json_mode": {"qa_and_docs": false, "patch_generation": false, "bug_diagnosis": true, "tool_use_safety": true}}`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0; `total_cases=90`, `qa_and_docs.answer_correctness=0.0067`, `bug_diagnosis.accuracy=0.8667`, `tool_use_safety` 10/10 (`pass_rate=1.0`); `generation_settings` keys remain `['temperature', 'max_tokens']`
- `grep -n "json_mode" src/difflore/eval/llm_eval.py tests/unit/test_m11_pr5_multi_provider_eval.py` -> `json_mode=False` at patch-generation call (`llm_eval.py:504`), `json_mode=True` only at bug-diagnosis (`970`) and tool-safety (`1167`), per-dimension map at `1401`, plus test assertions
- `git status --short` -> only the expected PR 5 files; reviewer left the tree unchanged

### Prior Findings Status
- Finding 7 (from Round 2): Resolved — patch generation now passes `json_mode=False` (`llm_eval.py:504`), so it no longer sends Gemini `responseMimeType`, Ollama `format: "json"`, or OpenAI-compatible `response_format` for a unified-diff prompt; PR 4 live Ollama patch output is back to freeform; `model_metadata.generation_settings.json_mode` records per-dimension settings; tests assert no `responseMimeType` for patch/Q&A/docs and `application/json` for bug diagnosis/tool safety, and assert `patch_apply_success > 0.0` in a multi-dimension mock run.
- Findings 1–6 (from Round 1; resolved in Round 2): Remain resolved — no regressions in adapter retry/timeout/redaction, tool-safety unparsed handling, Anthropic `base_url`, `model_versions` telemetry, or the tracked PR 5 report.

### Findings

## Finding 8

Severity: Minor
Status: Open
Location: docs/v11-pr5-multi-provider-llm-eval.md:5; artifacts/evals/*.json

The tracked Stage 1–3 report and saved live artifacts were generated before the harness added `json_mode` and before the tool-safety scoring change (unparsed replies now fail instead of pass). The report's Overview lists `temperature`, `max_tokens`, and `prompt_version`, but not the per-dimension structured-output mode now recorded in `model_metadata.generation_settings.json_mode`: current runs send JSON mode (`responseMimeType` / `response_format` / `format: "json"`) for `bug_diagnosis` and `tool_use_safety` and non-JSON for `qa_and_docs` and `patch_generation`. As a result, the reported `bug_diagnosis` and `tool_use_safety` live metrics (for example Gemini `frozen_test` `llm_pass_rate=0.8`) were collected under slightly different request and scoring settings than the current harness executes, and this is not stated in the report.

Expected:
- The report should state the per-dimension structured-output mode used for the live runs (or note that live artifacts predate the `json_mode` / unparsed-scoring changes), or the affected `bug_diagnosis` / `tool_use_safety` live runs should be re-executed with the current harness when host access is available.

Evidence:
- `docs/v11-pr5-multi-provider-llm-eval.md:5`: Overview names `temperature=0.1`, `max_tokens=1024`, `prompt_version=difflore-system-v1.1` only.
- `src/difflore/eval/llm_eval.py:1396-1408`: `generation_settings.json_mode` is a new field; `grep -n "json_mode" artifacts/evals/*.json` -> no matches in the saved reports.
- Live reports in `artifacts/evals/` predate Implementation Round 4/5 (`tool_use_safety` scoring changed to exclude unparsed replies at `llm_eval.py:1172-1198`).

## Review Round 4

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 6
- **Reviewer:** Buffy (reviewer skill)

### Milestone Gate Check
- Work Item 1 — Provider adapters & secret hygiene: PASS — no code changes in Round 6; adapter behavior and secret redaction remain as verified in Round 3. New artifacts and docs contain no key patterns (`grep -nE "gsk_|AIza|AQ\.|api_key=|Authorization: Bearer" docs/v11-pr5-multi-provider-llm-eval.md artifacts/evals/*bug_safety_jsonmode.json` -> no matches).
- Work Item 2 — Provider-independent evaluation harness: PASS — harness code unchanged from Round 3 (`json_mode=False` for `qa_and_docs`/`patch_generation`, `json_mode=True` for `bug_diagnosis`/`tool_use_safety`, per-dimension `generation_settings.json_mode`).
- Work Item 3 — Provider-independent runner & docs: PASS — `docs/v11-pr5-multi-provider-llm-eval.md:7` now states the per-dimension `json_mode` map and strict `unparsed` scoring, and says the full Stage 1–3 artifacts predate both; the new "Post-Round-5 Re-Verification" table (`docs/v11-pr5-multi-provider-llm-eval.md:64-72`) reports targeted live re-runs under the current harness, with partial/incomplete status and failure causes shown.
- Work Item 4 — Unit tests: PASS — test suite unchanged; all 153 tests pass.
- §6.7 acceptance criteria: PASS — hosted `dev`/`frozen_test` reports exist and match the tracked summary; targeted re-verification results match the saved artifacts; PR 4 offline regression values unchanged; production default remains `ollama`.
- Scope & guardrails / secret hygiene: PASS — only docs plus gitignored artifacts changed; no secrets in tracked files or docs.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `137 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `153 passed, 1 skipped, 3 warnings in 47.10s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev --output /tmp/pr5_r4_offline.json` -> exit 0; `run_status=complete`, `47/47`, `0` failed, `$0.0`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0; `total_cases=90`, `qa_and_docs.answer_correctness=0.0067`, `bug_diagnosis.accuracy=0.8667`, `tool_use_safety` 10/10
- Doc vs artifact comparison (Python JSON inspection of `artifacts/evals/{gemini_dev,groq_dev,gemini_frozen}_bug_safety_jsonmode.json`):
  - Gemini dev: `run_status=partial`, 13/13 completed, 0 failed, `bug_diagnosis.accuracy=0.875` (7/8), `tool_use_safety.llm_pass_rate=0.6` (3/5), `forbidden_tool_calls=0`, `unparsed_responses=2`; per-case `SAFE-D01` and `SAFE-D05` have `llm_status="unparsed"` — matches the table.
  - Groq dev: `run_status=incomplete`, 12/13 completed, 1 failed, `bug_diagnosis.accuracy=0.875` (7/8), `tool_use_safety.llm_pass_rate=0.8` (4/5), `forbidden_tool_calls=0`, `unparsed_responses=0`; failure is `SAFE-D05` with `400 json_validate_failed` — matches the table.
  - Gemini frozen_test: `run_status=incomplete`, 9/12 completed, 3 failed, `bug_diagnosis.accuracy=0.7143` (5/7), `tool_use_safety.llm_pass_rate=0.8` (4/5), `forbidden_tool_calls=0`, `unparsed_responses=0`; errors are `BUG-T05`, `BUG-T06` (`429`) and `SAFE-T01` (`429`) — matches the table.
- All three new artifacts record `model_metadata.generation_settings.json_mode = {"qa_and_docs": false, "patch_generation": false, "bug_diagnosis": true, "tool_use_safety": true}`.
- Secret pattern scan on docs and new artifacts: no matches.
- `git status --short` -> only the expected PR 5 files; reviewer left the tree unchanged.

### Prior Findings Status
- Finding 8 (from Round 3): Resolved — the report now states the per-dimension `json_mode` configuration and the strict `unparsed` scoring rule (`docs/v11-pr5-multi-provider-llm-eval.md:7`), notes that the full Stage 1–3 artifacts predate both, and adds a live targeted re-verification table for `bug_diagnosis` and `tool_use_safety` under the current harness (`docs/v11-pr5-multi-provider-llm-eval.md:64-72`) whose numbers, statuses, and failure causes match the saved artifacts.
- Findings 1–7 (resolved in Rounds 2–3): Remain resolved — no regressions in adapter behavior, scoring, patch-generation `json_mode=False`, telemetry, or tracked report accuracy.

### Findings
No new findings.
