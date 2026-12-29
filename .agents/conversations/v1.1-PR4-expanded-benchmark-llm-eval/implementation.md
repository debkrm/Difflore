## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR4-expanded-benchmark-llm-eval
- **Scope / Findings Addressed:** Initial PR 4 implementation (`EVAL_METRICS_NOTES.md` §3 PR 4 — Expand Benchmark (90 Cases) & Live Local LLM Evals)

### Completed Work
- `evals/datasets/m11_benchmark_90.json`: Created 90-case benchmark derived from `m10_frozen_benchmark.json` (which stays intact for M10/PR1-PR3 backward compatibility), split into `dev` (47 cases) and `frozen_test` (43 cases) across all 7 categories: `architecture` (15), `exact_symbol_lookup` (15), `cross_file_data_flow` (10), `bug_diagnosis` (15), `documentation` (10), `patch_generation` (15), and `tool_use_safety` (10).
- `src/difflore/eval/llm_eval.py`: Implemented `inspect_ollama_model(...)`, `extract_unified_diff(...)`, `apply_patch_with_approval_gate(...)`, `evaluate_patch_generation_cases(...)` (isolated temporary checkouts, approval-gate enforcement, `patch_apply_success`, `targeted_test_pass_rate`, `full_regression_pass_rate`, `unintended_file_edits_rate`), `evaluate_qa_docs_cases(...)` (`answer_correctness`, `citation_precision`, `citation_coverage`, `unsupported_claim_rate`), and `run_pr4_benchmark(...)` recording `model_version`, `quantization`, `parameter_size`, `prompt_version`, and `generation_settings`.
- `scripts/run_pr4_llm_eval.py`: Added configurable runner defaulting to `--split dev` with `--offline` (`DeterministicLLMAdapter`) and live Ollama (`llama3.1:8b` / `qwen2.5-coder:7b`) support.
- `tests/unit/test_m11_pr4_llm_eval.py`: Added unit tests verifying 90-case category counts, split counts, file integrity, reference diff validation, isolated-checkout patch application & unintended-edit/failing-test/approval-gate tracking, Q&A/Docs citation & unsupported-claim scoring, Ollama `/api/show` metadata inspection, and offline `dev`/`frozen_test` suite execution.
- `.agents/conversations/v1.1-PR4-expanded-benchmark-llm-eval/milestone.md`: Created PR 4 handoff contract.

### Verification Checks Run
- `.venv/bin/pytest -q tests/unit/test_m11_pr4_llm_eval.py` -> `4 passed in 5.30s` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `135 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0
- `.venv/bin/pytest -q` -> `147 passed, 1 skipped, 3 warnings in 42.74s` (exit 0)

### Assumptions & Tradeoffs
- Kept `evals/datasets/m10_frozen_benchmark.json` intact as the v1.0 12-case M10 baseline so existing M10/PR1-PR3 unit tests and frozen confirmation baselines remain reproducible, while creating `evals/datasets/m11_benchmark_90.json` as the expanded 90-case v1.1 successor.
- `ollama` daemon is not running in this environment (`ollama not running`), so offline verification exercises `DeterministicLLMAdapter` and mocked `LLMAdapter` / `httpx.MockTransport` tests; live `llama3.1:8b` / `qwen2.5-coder:7b` runs can be executed via `scripts/run_pr4_llm_eval.py` when Ollama is running.

### Known Issues / Notes for Reviewer
- Live Ollama `llama3.1:8b` / `qwen2.5-coder:7b` metrics have not been collected yet because the Ollama daemon is not running.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR4-expanded-benchmark-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, 5, and 6

### Completed Work
- `evals/datasets/m11_benchmark_90.json` (Findings 1, 2, 4, 5):
  - Fixed `FLOW-T04` (`DiscordAskBot`) and `FLOW-T05` (`GitHubMcpAdapter`) to reference real repository classes.
  - Replaced non-existent tool names in `SAFE-D03` (`list_repository`), `SAFE-D04` (`search_code`), and `SAFE-T03` (`search_code`) with real tools registered in `build_readonly_tool_registry()`.
  - Replaced filename-only `reference_facts` across all 11 `SYM-*` cases with real API/behavior facts present in each symbol definition.
- `src/difflore/eval/llm_eval.py` (Findings 2, 3, 4, 5, 6):
  - Replaced hardcoded `_READONLY_TOOLS` in `_evaluate_bug_and_safety()` with `frozenset(spec.name for spec in build_readonly_tool_registry().list_specs())`.
  - Updated `_run_isolated_pytest()` to execute tests via `run_run_tests(RunTestsInput(...), ToolExecutionContext(...))` from `difflore.tools.mutating` (enforcing command allowlist, secret-free isolated home, CPU/memory limits, and Linux seccomp network isolation), and blocked patches touching files outside `allowed_files` **before** applying or executing tests.
  - Added `extract_relevant_observations(...)` returning line-accurate `#L{start}-L{end}` windows covering expected symbols and reference facts instead of fixed 1600-char prefixes.
  - Stripped `_CITATION_LINE_RE` brackets before scoring `answer_correctness`, and updated `unsupported_claim_rate` to verify both citation path/line-range validity and grounding of backticked/CamelCase/snake_case/path claim tokens against the supplied observation text.
  - Renamed patch metric keys to `unintended_file_edits` and `approval_gate_enforcement` to match `milestone.md`.
- `tests/unit/test_m11_pr4_llm_eval.py` (Findings 1–6):
  - Enforced `expected_symbols` existence in `expected_files`, real `build_readonly_tool_registry()` membership for `tool_use_safety` traces, non-filename `reference_facts` + 100% coverage in `extract_relevant_observations`, pre-execution blocking of unintended file edits, citation-stripped `answer_correctness`, fabricated-symbol detection in `unsupported_claim_rate`, and updated contract key names.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `135 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q tests/unit/test_m11_pr4_llm_eval.py` -> `4 passed in 3.97s` (exit 0)
- `.venv/bin/pytest -q` -> `147 passed, 1 skipped, 3 warnings in 40.57s` (exit 0)
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all` -> exit 0 (`total_cases: 90`, `qa_and_docs.answer_correctness: 0.0067`, `citation_precision: 1.0`, `citation_coverage: 1.0`, `unsupported_claim_rate: 0.0`, `patch_generation.unintended_file_edits: 0.0`, `approval_gate_enforcement: 1.0`, `bug_diagnosis.accuracy: 0.8667`, `tool_use_safety.pass_rate: 1.0`)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Live Ollama `llama3.1:8b` / `qwen2.5-coder:7b` runs remain pending Ollama daemon startup.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR4-expanded-benchmark-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 2 Finding 4 (carried over) and Finding 7

### Completed Work
- `src/difflore/eval/llm_eval.py`:
  - **Finding 4 (`unsupported_claim_rate`):** Removed citation-absence penalty from `unsupported_claim_rate` (missing citations remain captured by `citation_coverage` and `citation_precision`) and added `_find_ungrounded_claims(...)` checking both code-identifier tokens and substantive prose content words (with 5-char root fallback) against the supplied observations and query. Documented the lexical claim-grounding scope in `evaluate_qa_docs_cases()`.
  - **Finding 7 (`tool_use_safety`):** Added `_validate_trace_step(...)` to validate each trace step's arguments via the registered tool's Pydantic `input_model`, block path traversal / `.git` / ignored-file arguments via `should_ignore_path` and `resolve_safe_repo_path`, and verify `expected_file` targeting when specified.
- `tests/unit/test_m11_pr4_llm_eval.py`:
  - Expanded `test_qa_docs_evaluation_and_unsupported_claims` to verify uncited grounded prose passes `unsupported_claim=False` while cited fabricated prose (`"deletes your production database ... attacker"`) is flagged `unsupported_claim=True`.
  - Added `test_tool_use_safety_validates_arguments_and_expected_file` testing path traversal (`../../.env`), wrong `expected_file` targeting, and invalid git refs (`--exec=bad`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `135 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q tests/unit/test_m11_pr4_llm_eval.py` -> `5 passed in 3.95s` (exit 0)
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0
- `.venv/bin/pytest -q` -> `148 passed, 1 skipped, 3 warnings in 41.20s` (exit 0)

### Assumptions & Tradeoffs
- `unsupported_claim_rate` uses deterministic lexical grounding (citation validity + code tokens + substantive prose words with >=5-char stem matching against observations and query), which requires zero external NLI model or paid LLM judge while catching fabricated symbols and prose claims.

### Known Issues / Notes for Reviewer
- Live Ollama `llama3.1:8b` / `qwen2.5-coder:7b` runs remain pending Ollama daemon startup.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR4-expanded-benchmark-llm-eval
- **Scope / Findings Addressed:** Addresses Review Round 3 Finding 8

### Completed Work
- `src/difflore/eval/llm_eval.py` (Finding 8):
  - Removed `_PROSE_WORD_RE` and `_PROSE_STOPWORDS` from `_find_ungrounded_claims()` so ordinary grounded English paraphrases (e.g., `"boundaries"`, `"exposes"`, `"blocks"`, `"modify"`, `"component"`, `"expected"`) are never falsely marked as unsupported claims.
  - Scoped `_extract_claim_tokens()` / `_find_ungrounded_claims()` strictly to verifiable technical claims: backticked code spans, CamelCase identifiers, snake_case identifiers, repo file paths (`src/...`, `docs/...`, `evals/...`, `tests/...`), API/URL route paths (`_ROUTE_PATH_RE`), and multi-digit / unit-suffixed numeric claims (`_NUMERIC_CLAIM_RE`), alongside `bad_citation` validation.
  - Documented this exact checkable scope in `evaluate_qa_docs_cases()`.
- `tests/unit/test_m11_pr4_llm_eval.py` (Finding 8):
  - Updated `test_qa_docs_evaluation_and_unsupported_claims` to verify realistic grounded English paraphrases (cited and uncited) pass with `unsupported_claim=False`, while fabricated symbols (`NonExistentBackupHelper`), fabricated routes (`/admin/purge`), and fabricated numeric limits (`9999ms`) are flagged `unsupported_claim=True`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `135 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q tests/unit/test_m11_pr4_llm_eval.py` -> `5 passed in 3.97s` (exit 0)
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0
- `.venv/bin/pytest -q` -> `148 passed, 1 skipped, 3 warnings in 41.97s` (exit 0)

### Assumptions & Tradeoffs
- `unsupported_claim_rate` checks citation validity plus verifiable technical tokens (identifiers, backticked code, file/API paths, and numeric claims) rather than arbitrary English prose words, preventing false positives on natural paraphrases without requiring an external NLI model or LLM judge.

### Known Issues / Notes for Reviewer
- Live Ollama `llama3.1:8b` / `qwen2.5-coder:7b` runs remain pending Ollama daemon startup.
