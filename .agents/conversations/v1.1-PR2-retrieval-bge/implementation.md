## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR2-retrieval-bge
- **Scope / Findings Addressed:** Initial PR 2 implementation (`EVAL_METRICS_NOTES.md` §3 PR 2 — Retrieval Diagnostics & `BAAI/bge-small-en-v1.5` Experiment)

### Completed Work
- `src/difflore/rag/embeddings.py`: Exported canonical `BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "`.
- `src/difflore/rag/qdrant_store.py`: Added `RetrievalStrategy` and `QdrantChunkStore.search_strategy(...)` supporting all 5 configurations (`bm25_only`, `vector_only`, `hybrid_rrf`, `hybrid_weighted` with per-modality min-max normalization and weight validation, and `bm25_candidates_vector_rescore` fetching BM25 candidates and rescoring via dense similarity).
- `evals/datasets/m11_retrieval_dev.json`: Created 20-case development dataset (`10` `exact_identifier`, `10` `natural_language_architecture`) disjoint from `evals/datasets/m10_frozen_benchmark.json` with verified repository paths and symbols.
- `src/difflore/eval/retrieval_experiment.py`: Implemented `run_pr2_retrieval_experiment(...)`, `default_pr2_configurations(...)`, `load_retrieval_experiment_cases(...)`, and deterministic `bootstrap_ci(...)`. Tunes `hybrid_weighted` weights and selects the winning `(variant, configuration)` strictly on development cases across `raw_query` vs `bge_instructed_query`, reports per-category counts, `Recall@k`, `MRR`, `Exact Symbol Hit Rate`, bootstrap 95% CIs, and end-to-end latencies, and confirms on `m10_frozen_benchmark.json` without tuning on frozen test cases.
- `scripts/run_bge_retrieval_experiment.py`: Added configurable runner supporting `--offline` (`HashEmbeddingAdapter(64)`) and live `SentenceTransformersEmbeddingAdapter` (`BAAI/bge-small-en-v1.5`, 384d normalized) comparisons.
- `tests/unit/test_m11_retrieval_experiment.py`: Added unit tests for `search_strategy`, dev dataset integrity and disjointness from frozen test, deterministic bootstrap CIs, and end-to-end dev-only selection + frozen confirmation.
- `.agents/conversations/v1.1-PR2-retrieval-bge/milestone.md`: Created PR 2 handoff contract.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts/run_bge_retrieval_experiment.py` -> `127 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts/run_bge_retrieval_experiment.py` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `136 passed, 1 skipped, 3 warnings in 21.99s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0 (20 dev cases: `10` `exact_identifier`, `10` `natural_language_architecture`; 2 frozen test confirmation cases; all 5 configurations + bootstrap 95% CIs reported)

### Assumptions & Tradeoffs
- `sentence-transformers` (`difflore[ml]`) is not installed in `.venv` and `BAAI/bge-small-en-v1.5` is not cached locally yet, so CI/offline verification exercises `HashEmbeddingAdapter(64)` via `--offline`; live `BAAI/bge-small-en-v1.5` measurement is ready to run via `scripts/run_bge_retrieval_experiment.py` once `difflore[ml]` is installed.

### Known Issues / Notes for Reviewer
- Live `BAAI/bge-small-en-v1.5` numbers have not been collected yet pending user approval to install `difflore[ml]` (`sentence-transformers`) and download the model weights.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR2-retrieval-bge
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, and 5

### Completed Work
- `src/difflore/eval/retrieval_experiment.py` (Findings 1, 4):
  - Computed `candidate_recall_at_16` per case in `_evaluate_configuration()` (using `bm25_only` at `candidate_k` for `bm25_candidates_vector_rescore` and `cfg.strategy` at `candidate_k` for the other 4 strategies) and aggregated `candidate_recall_at_16` + `candidate_recall_at_16_ci_95` in `_aggregate_case_rows()` for overall, per-category, and frozen confirmation metrics.
  - Updated `_build_indexed_store()` (and `src/difflore/eval/benchmark.py` for consistency) to pass stringified `branch_names={str(c.branch_id): "main" for c in chunks}` into `upsert_chunks()`.
- `evals/datasets/m11_retrieval_dev.json` (Finding 2):
  - Replaced `DEV-SYM-002` (`src/difflore/rag/retrieval.py`) and `DEV-SYM-008` (`src/difflore/api/middleware.py`) with `create_app` (`src/difflore/api/main.py`) and `LocalArtifactStorage` (`src/difflore/storage/local.py`) so the dev dataset has zero expected-file overlap and zero query overlap with `evals/datasets/m10_frozen_benchmark.json`.
- `src/difflore/rag/qdrant_store.py` (Finding 3):
  - Validated `strategy` against `_VALID_STRATEGIES` first in `search_strategy()`, and raised `ValidationError` consistently whenever `query_vector is None` for any vector-dependent strategy (`vector_only`, `hybrid_rrf`, `hybrid_weighted`, `bm25_candidates_vector_rescore`).
- `scripts/run_bge_retrieval_experiment.py` (Finding 5):
  - Added `--revision` CLI option (default `"unspecified"`) passed into `SentenceTransformersEmbeddingAdapter(..., revision=args.revision)`.
- `tests/unit/test_m11_retrieval_experiment.py` (Findings 1, 2, 3):
  - Strengthened assertions to check `candidate_recall_at_16` and `candidate_recall_at_16_ci_95` across overall and per-category breakdowns, zero file-level overlap between `m11_retrieval_dev.json` and `m10_frozen_benchmark.json`, and consistent `ValidationError` behavior for unsupported strategies and missing `query_vector` across all vector-dependent strategies.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts/run_bge_retrieval_experiment.py` -> `127 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts/run_bge_retrieval_experiment.py` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `136 passed, 1 skipped, 3 warnings in 23.58s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline 2>/dev/null | grep -c "candidate_recall_at_16"` -> `70` (exit 0)

### Assumptions & Tradeoffs
- `candidate_recall_at_16` evaluates the candidate pool at `candidate_k` (default `16`) separately from timing the `top_k` call so end-to-end latency remains uncontaminated by diagnostic candidate scoring.

### Known Issues / Notes for Reviewer
- Live `BAAI/bge-small-en-v1.5` execution still requires installing `difflore[ml]` (`sentence-transformers`) and downloading the model weights (per user choice, left for explicit approval).
