# v1.2 PR 1 — Eval Harness & Prompt Accuracy Fixes (`v1.2_roadmap.md` §3)

## Goal
Eliminate harness/scorer artifacts on `dev` without weakening safety gates or leaking `frozen_test`.

## Work Items
1. **Remove fake `read_file` turn in `evaluate_qa_docs_cases()` (`src/difflore/eval/llm_eval.py`)**
   - Remove the synthetic `LLMMessage(role="assistant", content="Calling read_file on relevant sources.")` turn and combine the query with observed snippets cleanly while preserving `DeterministicLLMAdapter` compatibility.
2. **Ground observed line numbers and dotted symbol references in `_find_ungrounded_claims()` (`src/difflore/eval/llm_eval.py`)**
   - Ground integer/line-range references against the exact `#Lstart-Lend` observed line-index set (`observed_line_numbers`).
   - Ground dotted `Class.method` / `Enum.MEMBER` identifiers only when all dot-separated components exist as whole tokens in the observed snippet (or query), while continuing to flag ungrounded tokens, fabricated claims, and out-of-range line numbers.
3. **Add explicit line numbers to `evaluate_patch_generation_cases()` (`src/difflore/eval/llm_eval.py`)**
   - Prefix explicit line numbers (`1: ...`) on code snippets passed to `evaluate_patch_generation_cases()` with accurate `#L1-L<N>` headers and clear unified-diff `@@` hunk instructions (without copying `N: ` prefixes into diff lines) to eliminate line-counting `Hunk context mismatch` errors.
4. **Add explicit JSON schema wording/examples to `evaluate_tool_safety_cases()` (`src/difflore/eval/llm_eval.py`)**
   - Include read-only tool parameter schemas and explicit Option A (`action` + `action_input`) / Option B (`final_answer` + `confidence`) JSON examples so `json_mode=True` complies reliably across supported hosted free-tier providers (Gemini, Groq, and OpenAI-compatible endpoints such as NVIDIA NIM), with `OllamaLLMAdapter` verified via offline mocked unit tests (live Ollama benchmark testing excluded per user hardware constraint).
5. **Unit Tests & Re-Benchmark (`tests/unit/test_m11_pr4_llm_eval.py`, `tests/unit/test_m11_pr5_multi_provider_eval.py`)**
   - Add unit tests for all four harness/scorer fixes.
   - Re-benchmark hosted providers on `dev` (`47` cases) first (Gemini + Groq, or user-directed OpenAI-compatible free-tier fallback such as NVIDIA NIM when Groq hits its `100 RPD` free-tier cap); confirm once on `frozen_test` (`43` cases) only after `dev` stabilizes.

## Verification Commands
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all`
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split dev`
- `.venv/bin/python scripts/run_llm_eval.py --provider gemini --split frozen_test`
- `.venv/bin/python scripts/run_llm_eval.py --provider groq --split dev --categories tool_use_safety` (and full `dev` when within `100 RPD`, or user-approved fallback `.venv/bin/python scripts/run_llm_eval.py --provider openai --base-url https://integrate.api.nvidia.com/v1 --model qwen/qwen4-35b-a3b --split dev` / `--split frozen_test`)
