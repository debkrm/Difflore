# Milestone 5 Implementation Log

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M05-bug-diagnosis-fix
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `src/difflore/fix/log_normalizer.py`: Implemented `normalize_error_log` with secret redaction, ANSI/timestamp/address normalization, Python/JS stack-frame extraction, and candidate file/symbol extraction.
- `src/difflore/fix/classifier.py`, `evals/datasets/m05_bug_logs.json`, and `docs/m05-bug-classifier-eval.md`: Implemented `BaselineBugClassifier` covering all 7 bug categories plus `unknown/needs investigation` abstention, a 16-case labeled bug-log dataset, and `evaluate_bug_classifier` (16/16 accuracy, 1.0000 macro F1).
- `src/difflore/tools/fix_tools.py`: Added strictly `ActionClass.READ_ONLY` tools `discover_tests`, `select_tests`, and `get_test_logs` via `build_fix_tool_registry`, supporting both local workspaces and PostgreSQL `IndexedFile`/`IndexingJob` + `LocalArtifactStorage` fallbacks.
- `src/difflore/fix/patcher.py`: Implemented `validate_unified_diff` for static diff header/hunk parsing, path-traversal/secret-file blocking, context-line verification against repo/indexed files, and in-memory Python AST syntax validation without touching disk.
- `src/difflore/fix/service.py`, `src/difflore/api/routes/v1/fix.py`, `src/difflore/api/deps.py`, `src/difflore/api/schemas.py`, `src/difflore/api/routes/v1/router.py`, and `src/difflore/bot/discord_bot.py`: Implemented proposal-only `FixService.diagnose` (with insufficient-evidence abstention, invalid-patch discarding, and diff artifact persistence), `POST /api/v1/fix`, and Discord `/fix` slash command registration and interaction handling.
- `tests/unit/test_fix_normalizer_classifier_patcher.py`, `tests/integration/test_fix_service_and_tools.py`, and `tests/e2e/test_fix_api_e2e.py`: Added unit, integration, and e2e tests covering log normalization, classifier evaluation, static diff validation, test discovery/selection/log tools, proposal persistence, abstention, and `/api/v1/fix` e2e without modifying the repository.

### Verification Checks Run
- `.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs.json'), indent=2))"` -> `total_cases=16, correct=16, accuracy=1.0, macro_f1=1.0` (exit 0).
- `.venv/bin/pytest tests -q` -> `73 passed, 1 skipped, 2 warnings in 4.93s` (exit 0; skipped test is in `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset).
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0).
- `.venv/bin/ruff format --check src tests` -> `83 files already formatted` (exit 0).
- `docker compose config -q` -> exit 0.

### Assumptions & Tradeoffs
- Used a deterministic weighted-pattern + calibrated-margin classical baseline (`BaselineBugClassifier`) for M05 so the core workflow has zero new ML dependencies and calibrated abstention before M10 fine-tuning.

### Known Issues / Notes for Reviewer
- Live Ollama and live Discord Gateway connections were not exercised in this offline environment; `FixService` and Discord `/fix` are verified via `DeterministicLLMAdapter` and `httpx.MockTransport`.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M05-bug-diagnosis-fix
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1 through 6

### Completed Work
- `src/difflore/fix/service.py`: Updated `FixService.diagnose` to abstain (`status="insufficient_evidence"`, `proposed_diff=None`, non-empty `missing_evidence`) whenever `classification.is_unknown` OR `not search_res.results`, even on an indexed repository (Finding 1), and populated `indexed_files` from all `CodeChunk` rows on the pinned branch instead of only top retrieved citations (Finding 2).
- `src/difflore/fix/patcher.py`: Updated `validate_unified_diff` to reject diffs targeting files absent from `repo_dir`/`indexed_files` rather than skipping verification (Finding 2).
- `evals/datasets/m05_bug_logs_holdout.json` and `docs/m05-bug-classifier-eval.md`: Added an 8-case held-out evaluation split (`accuracy=1.0000`, `macro_f1=1.0000`) and explicitly documented in-sample tuning vs held-out metrics and dataset size limitations (Finding 3).
- `src/difflore/tools/fix_tools.py`: Updated `run_get_test_logs` to fail closed (`ServiceUnavailableError`) when `artifact_ref` is requested without a database session for repository ownership verification (Finding 4).
- `README.md` and `evals/README.md`: Documented `/api/v1/fix` and Discord `/fix` usage in `README.md` and listed `m05_bug_logs.json` + `m05_bug_logs_holdout.json` in `evals/README.md` (Finding 5).
- `src/difflore/fix/__init__.py`: Added package `__init__.py` docstring (Finding 6).
- `tests/unit/test_fix_normalizer_classifier_patcher.py` and `tests/integration/test_fix_service_and_tools.py`: Added tests for missing-target diff rejection, held-out classifier evaluation, `get_test_logs` fail-closed DB ownership check, and `unknown`/low-confidence abstention on an indexed repository.

### Verification Checks Run
- `.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs_holdout.json'), indent=2))"` -> `total_cases=8, correct=8, accuracy=1.0, macro_f1=1.0` (exit 0).
- `.venv/bin/pytest tests -q` -> `73 passed, 1 skipped, 2 warnings in 5.02s` (exit 0; skipped test is in `tests/integration/test_live_services_rq.py` when `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset).
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0).
- `.venv/bin/ruff format --check src tests` -> `84 files already formatted` (exit 0).
- `docker compose config -q` -> exit 0.

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Live Ollama and live Discord Gateway connections were not exercised in this offline environment; `FixService` and Discord `/fix` are verified via `DeterministicLLMAdapter` and `httpx.MockTransport`.
