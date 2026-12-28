## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M10-evaluation-finetuning
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `evals/datasets/m10_frozen_benchmark.json`: Froze 12 representative evaluation cases across all 6 required categories (`code_completion`, `architecture_question`, `bug_report`, `patch_generation`, `documentation`, `tool_use_trace`).
- `evals/datasets/m10_bug_logs_extended.json`: Created 40 repository-split bug log cases (`train`: 24, `val`: 8, `test`: 8) with zero repository overlap across splits.
- `src/difflore/eval/corpus.py` & `evals/datasets/m10_training_corpus/`: Implemented `build_safe_training_corpus` with permissive SPDX license filtering, secret detection/redaction, and deterministic repository-level `train`/`val`/`test` JSONL splits (`train`: 653 chunks, `val`: 67 chunks, `test`: 10 chunks, 1 secret file filtered, 99 ignored files).
- `src/difflore/eval/benchmark.py`: Implemented `run_m10_retrieval_comparison` comparing `vector`, `lexical`, and `hybrid` retrieval on frozen architecture cases.
- `src/difflore/eval/finetune.py` & `evals/models/bug_classifier_v1.1.0.json`: Implemented `FineTunedBugClassifier` (Multinomial Naive Bayes over normalized unigram/bigram/error-type features) and `train_bug_classifier_experiment`; improved held-out test accuracy from `0.2500` to `0.7500` (`+0.5000`) and Macro F1 from `0.1562` to `0.6667` (`+0.5105`) with `0` regressions, `0.0305 ms` avg latency, and `$0.00` cost.
- `src/difflore/eval/registry.py` & `evals/models/registry.json`: Implemented `ModelRegistry` with SHA-256 artifact verification, semantic versioning (`v1.0.0-baseline`, `v1.1.0-finetuned-bugclf`), and `hybrid`/`finetuned`/`baseline` routing with automatic baseline fallback.
- `docs/m10-evaluation-report.md`, `docs/m10-model-registry.md`, `evals/README.md`: Documented evaluation methodology, measured results, safe corpus curation, model versioning, and hybrid deployment recommendation.
- `tests/unit/test_m10_eval_finetuning.py`: Added unit tests covering frozen dataset categories, license/secret filtering, zero-leakage repo splits, retrieval comparison, fine-tuning held-out improvement, and registry fallback.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped` in 16.51s (exit 0)

### Assumptions & Tradeoffs
- In accordance with the Difflore Free-Build Rule, the narrow-objective fine-tuned model uses a lightweight, deterministic Multinomial Naive Bayes classifier (`FineTunedBugClassifier`) serialized to JSON so training, evaluation, and inference require zero paid SaaS or GPU dependencies.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M10-evaluation-finetuning
- **Scope / Findings Addressed:** User-requested removal of fine-tuning from M10 (moved to a separate neural network / transformer project)

### Completed Work
- `MILESTONES.md` & `.agents/conversations/M10-evaluation-finetuning/milestone.md`: Updated Milestone 10 (`Evaluation, optimization, and corpus curation`) to remove in-repo fine-tuning work items, deliverables, and exit criteria, and explicitly note that neural network / transformer fine-tuning is a separate standalone project.
- `src/difflore/eval/finetune.py` & `evals/models/` (removed): Deleted fine-tuning trainer/experiment code and serialized `bug_classifier_v1.1.0.json` / `registry.json` artifacts.
- `src/difflore/eval/registry.py` & `src/difflore/eval/__init__.py`: Scoped `ModelRegistry` to baseline model versioning and rollback (`v1.0.0-baseline`) without fine-tuned model dependencies.
- `docs/m10-evaluation-report.md`, `docs/m10-model-registry.md`, `evals/README.md`: Updated reports to document that fine-tuning is excluded from Difflore v1 and moved to a separate neural network / transformer project, while Difflore v1 deploys baseline models + hybrid/lexical retrieval and provides the frozen benchmarks and safe repository-split corpus (`evals/datasets/m10_training_corpus/`).
- `tests/unit/test_m10_eval_finetuning.py`: Replaced fine-tuning assertions with baseline `ModelRegistry` versioning and rollback tests alongside frozen benchmark, safe corpus curation, and retrieval comparison tests.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `124 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped` in 16.44s (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M10-evaluation-finetuning
- **Scope / Findings Addressed:** Addresses Review Round 2 Findings 1, 2, 3, 4, 8, and 9

### Completed Work
- `evals/datasets/m10_frozen_benchmark.json` (Finding 1): Updated `M10-CC-001`, `M10-CC-002`, `M10-PATCH-001`, and `M10-PATCH-002` so all 12 frozen cases reference verified existing files in their declared repositories (`missing_files: []`).
- `src/difflore/eval/benchmark.py` & `docs/m10-evaluation-report.md` (Finding 2): Added reranking (`rerank_off` vs `rerank_on` via `_rerank_chunks`), prompt comparison (`baseline_prompt` vs `structured_citation_prompt` via `run_m10_prompt_comparison`), and full 6-category + file-integrity suite (`run_m10_benchmark_suite`), and updated `docs/m10-evaluation-report.md` with measured results.
- `pyproject.toml`, `evals/fixtures/sample_py_service/pyproject.toml`, `src/difflore/eval/corpus.py`, `scripts/build_m10_corpus.py`, `evals/datasets/m10_training_corpus/` (Findings 3, 9): Added `license = "MIT"` metadata, updated `detect_repo_license` to walk up to the `.git` root, added `generated_at` and `source_commit_sha` to `manifest.json`, added reproducible `scripts/build_m10_corpus.py`, and regenerated `m10_training_corpus/` (`train`: 658, `val`: 77, `test`: 10, `rejected_license_repositories: []`, zero stale `finetune` chunks).
- `MILESTONES.md`, `docs/prd.md`, `.agents/conversations/README.md`, `evals/README.md`, `AGENTS.md` (Finding 8): Updated remaining stale references to consistently state that Milestone 10 is `Evaluation, optimization, and corpus curation` and neural network / transformer fine-tuning is a separate standalone project outside Difflore v1.
- `tests/unit/test_m10_eval_finetuning.py` (Finding 4): Updated `test_m10_retrieval_comparison_runs_on_frozen_cases` to run `run_m10_benchmark_suite` on `Path(".")`, asserting `missing_files == []`, `lexical` Recall@8 `== 1.0`, reranking non-regression, prompt improvement, and tool-use trace safety.

### Verification Checks Run
- `.venv/bin/python scripts/build_m10_corpus.py` -> exited 0 (`train`: 658, `val`: 77, `test`: 10, all `MIT`)
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped` in 17.07s (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 4

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M10-evaluation-finetuning
- **Scope / Findings Addressed:** Addresses Review Round 3 Findings 10, 11, and 12

### Completed Work
- `src/difflore/eval/benchmark.py` (Findings 10, 12): Replaced the local `_rerank_chunks` heuristic with the production `SimpleLexicalReranker` (`difflore.rag.retrieval`); replaced the synthetic prompt stub in `run_m10_prompt_comparison` with real calls through `DeterministicLLMAdapter` comparing a minimal `baseline_prompt` against production `build_system_prompt` with `[repo@commit:path#Lx-Ly]` `OBSERVATION` grounding and `_CITATION_LINE_RE` scoring.
- `src/difflore/eval/corpus.py` & `evals/datasets/m10_training_corpus/manifest.json` (Finding 11): Added `git status --porcelain` check to record `working_tree_dirty` and append `-dirty` to `source_commit_sha` when built from uncommitted changes; regenerated corpus (`train`: 657, `val`: 81, `test`: 10).
- `docs/m10-evaluation-report.md` & `tests/unit/test_m10_eval_finetuning.py` (Findings 10, 11, 12): Updated report with exact measured `SimpleLexicalReranker` (`0.5000` Recall@8, `14.05 ms`), `DeterministicLLMAdapter` prompt comparison (`0.0000` -> `1.0000` final-answer and citation rate), and `working_tree_dirty` corpus provenance; updated unit test assertions accordingly.

### Verification Checks Run
- `.venv/bin/python scripts/build_m10_corpus.py` -> exit 0 (`train`: 657, `val`: 81, `test`: 10, `working_tree_dirty: true`)
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped` in 17.66s (exit 0)

### Assumptions & Tradeoffs
- Prompt comparison runs offline via `DeterministicLLMAdapter` (`difflore-deterministic-v1`) in accordance with the Difflore Free-Build Rule, as explicitly documented in `docs/m10-evaluation-report.md`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 5

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-28
- **Milestone:** M10-evaluation-finetuning
- **Scope / Findings Addressed:** Addresses Review Round 4 Finding 13 (Nit)

### Completed Work
- `docs/m10-evaluation-report.md` (Finding 13): Updated §1 wording to clarify that `SimpleLexicalReranker` showed no additional ranking gain over `rerank_off` on the 2-case architecture subset and added ~14 ms latency.

### Verification Checks Run
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped` in 17.12s (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Review Round 4 already recorded `Status: APPROVED` with only Nit Finding 13 open; this round resolves that nit.
