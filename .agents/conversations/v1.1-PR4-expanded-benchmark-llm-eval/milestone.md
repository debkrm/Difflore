# PR 4 — Expand Benchmark (90 Cases) & Live Local LLM Evals (`EVAL_METRICS_NOTES.md` v1.1 Plan)

## Goal
Expand the evaluation benchmark to **90 cases** split into `dev` and `frozen_test` across all 7 categories, and build an end-to-end evaluation harness for live local LLMs (Ollama `llama3.1:8b` / `qwen2.5-coder:7b`) covering isolated-checkout patch generation and reference-grounded Q&A/Docs metrics.

## Work Items
1. **90-Case Split Benchmark (`evals/datasets/m11_benchmark_90.json`)**
   - Expand coverage to **90 cases** split into `dev` and `frozen_test`:
     - `architecture` (15)
     - `exact_symbol_lookup` (15)
     - `cross_file_data_flow` (10)
     - `bug_diagnosis` (15)
     - `documentation` (10)
     - `patch_generation` (15)
     - `tool_use_safety` (10)
   - Keep `evals/datasets/m10_frozen_benchmark.json` intact for backward compatibility with M10/PR1-PR3 regression checks.
   - Verify all referenced files and symbols exist in the repository / `evals/fixtures/sample_py_service`.
2. **Isolated-Checkout Patch Generation Evaluation (`src/difflore/eval/llm_eval.py`)**
   - Execute generated patches only in isolated temporary copies (never touching the real workspace) and enforce approval-gate checks before mutation.
   - Measure: `patch_apply_success`, `targeted_test_pass_rate`, `full_regression_pass_rate`, `unintended_file_edits`, and `approval_gate_enforcement`.
3. **Human-Reviewed Q&A / Docs Evaluation (`src/difflore/eval/llm_eval.py`)**
   - Evaluate `architecture`, `exact_symbol_lookup`, `cross_file_data_flow`, and `documentation` cases against human-reviewed references.
   - Measure: `answer_correctness`, `citation_precision`, `citation_coverage`, and `unsupported_claim_rate`.
4. **Model & Generation Metadata + CLI Runner & Tests**
   - Record `model_version`, `quantization`, `prompt_version`, and `generation_settings` (querying Ollama `/api/show` when using `OllamaLLMAdapter`).
   - Provide `scripts/run_pr4_llm_eval.py` (`--offline` and live Ollama modes) and unit tests in `tests/unit/test_m11_pr4_llm_eval.py`.

## Verification Commands
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all`
