## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — Strict Development vs Frozen Test Separation: PASS — `_tune_weighted_fusion_on_dev()` and all configuration selection use only dev cases; frozen cases are evaluated only after dev selection in `run_pr2_retrieval_experiment()`, and the offline report has `selection_policy: "strictly_dev_only"` with `weighted_tuning.tuned_on: "dev"`. Minor dataset overlap noted in Finding 2.
- Work Item 2 — BGE Query Instruction & Embeddings: PASS — `BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "` is exported from `src/difflore/rag/embeddings.py:21`; `scripts/run_bge_retrieval_experiment.py` builds raw vs instructed adapters with `query_prefix=BGE_QUERY_INSTRUCTION` and `SentenceTransformersEmbeddingAdapter(model_name=args.model, dimension=args.dimension, normalize_embeddings=True)`.
- Work Item 3 — 5-Configuration Retrieval & Fusion Comparison: PASS — `QdrantChunkStore.search_strategy()` (`src/difflore/rag/qdrant_store.py:590`) implements all 5 strategies (`bm25_only`, `vector_only`, `hybrid_rrf`, `hybrid_weighted`, `bm25_candidates_vector_rescore`); `default_pr2_configurations()` compares all 5 per query variant; invalid weights and missing vectors for weighted/rescore raise `ValidationError`.
- Work Item 4 — Category Breakdown & Bootstrap Confidence Intervals: FAIL — per-category counts, `Recall@k`, `MRR`, `Exact Symbol Hit Rate`, and bootstrap 95% CIs are reported, but `candidate_recall@16` is not computed or reported anywhere. See Finding 1.
- Work Item 5 — Configurable Experiment Runner & Unit Tests: PASS — runner exposes `--offline`, live `BAAI/bge-small-en-v1.5` adapter path, and CLI options for datasets/model/top-k/candidate-k/warmup; unit tests pass. Note: the live `BAAI/bge-small-en-v1.5` path was not executed in this environment because `sentence-transformers` and the model weights are not installed/cached.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `129 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `136 passed, 1 skipped, 3 warnings in 17.97s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0; emitted dev dataset with 20 cases (`10` `exact_identifier`, `10` `natural_language_architecture`), 2 frozen confirmation cases, all 5 configurations for both `raw_query` and `bge_instructed_query`, and `dev_selected`; JSON stdout parses cleanly.
- Probe of offline report JSON for `candidate_recall` -> `0` matches (`grep -c "candidate_recall"` exit 1).
- Dev dataset integrity probe -> 20 loaded cases; `missing: []` for all expected files and expected symbols; `dev_queries` unique count 20.
- Dev vs frozen overlap probe -> frozen loaded retrieval cases = `M10-ARCH-001`, `M10-ARCH-002`; expected-file overlap = `['src/difflore/rag/retrieval.py']`; expected-symbol overlap = `[]`.

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/eval/retrieval_experiment.py:152-235

The PR 2 experiment report omits `candidate_recall@16`. `_evaluate_configuration()` passes `candidate_k` into `store.search_strategy()` but only scores the final `top_k` hits with `_score_hits()` (`recall_at_k`, `mrr`, `exact_symbol_hit`, `latency_ms`). `_aggregate_case_rows()` returns only `count`, `recall_at_k`, `mrr`, `exact_symbol_hit_rate`, their bootstrap CIs, and latency. Neither the overall nor the per-category metrics include `candidate_recall@16` (or bootstrap CI for it).

Expected:
- Work Item 4 requires reporting per-category counts, `Recall@k`, `MRR`, `Exact Symbol Hit Rate`, `candidate_recall@16`, and bootstrap 95% confidence intervals for overall and both categories.

Evidence:
- `_aggregate_case_rows()` (`src/difflore/eval/retrieval_experiment.py:152-179`) has no candidate-recall key.
- `_evaluate_configuration()` (`src/difflore/eval/retrieval_experiment.py:181-235`) computes only `recall`, `rr`, `sym_hit` from the final `top_k` hits before `candidate_k` is consumed by `search_strategy()`.
- Offline report JSON grep: `grep -c "candidate_recall" /tmp/pr2_offline_report.json` -> `0`; the report contains no candidate-pool recall metric for any configuration, category, or frozen confirmation.

## Finding 2

Severity: Minor
Status: Open
Location: evals/datasets/m11_retrieval_dev.json:15-20, 57-62; tests/unit/test_m11_retrieval_experiment.py:133-152

The development dataset and the frozen benchmark are only disjoint by query text. `DEV-SYM-002` expects `src/difflore/rag/retrieval.py`, which is also an expected file for frozen retrieval case `M10-ARCH-002`; `DEV-SYM-008` (`enforce_rate_limit`) expects `src/difflore/api/middleware.py`, the same expected file used by frozen trace case `M10-TRACE-001` (that trace case is not loaded as a retrieval case, but it is still in the frozen benchmark file). The test only asserts `dev_queries.isdisjoint(frozen_queries)` and does not check or document expected-file overlap.

Expected:
- Development cases should be cleanly separate from frozen confirmation targets, or the intended narrow query-level disjointness should be explicitly documented and enforced in the dataset integrity test.

Evidence:
- Overlap probe result: `file overlap: ['src/difflore/rag/retrieval.py']`; `symbol overlap: []`.
- `evals/datasets/m11_retrieval_dev.json:18` expects `src/difflore/rag/retrieval.py`; frozen `M10-ARCH-002` in `evals/datasets/m10_frozen_benchmark.json` expects `src/difflore/rag/qdrant_store.py` and `src/difflore/rag/retrieval.py`.
- `tests/unit/test_m11_retrieval_experiment.py:150-152` only compares normalized query strings.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/rag/qdrant_store.py:590-693

`search_strategy()` validates inputs inconsistently. For `vector_only` and `hybrid_rrf` with `query_vector=None`, it delegates to `search()`, which raises `ValueError` (`qdrant_store.py:468`, `491`), while `hybrid_weighted` and `bm25_candidates_vector_rescore` raise `ValidationError` (`qdrant_store.py:614-618`). In addition, an unsupported strategy string with `query_vector=None` reports "query_vector is required" instead of the unsupported strategy error, because the `query_vector is None` check precedes the final unsupported-strategy fallback (`qdrant_store.py:690-693`).

Expected:
- Validate the strategy value first, and raise `ValidationError` consistently for a missing `query_vector` across all vector-dependent strategies.

Evidence:
- `search()` raises `ValueError("query_vector is required for vector search")` at line 468 and `ValueError("query_vector is required for hybrid search")` at line 491.
- `search_strategy()` lines 605-611 delegate directly without validating `query_vector`; lines 614-618 raise `ValidationError` only after those branches; the unsupported-strategy `ValidationError` is at lines 689-693.

## Finding 4

Severity: Nit
Status: Open
Location: src/difflore/eval/retrieval_experiment.py:147

`_build_indexed_store()` passes `branch_names={c.branch_id: "main" for c in chunks}`, using `uuid.UUID` keys. `upsert_chunks()` looks up `branch_map.get(str(chunk.branch_id), "")` (`src/difflore/rag/qdrant_store.py:375`), so the persisted `branch_name` payload is empty for every experiment chunk. (The same pattern already exists in `src/difflore/eval/benchmark.py:144` and does not affect PR 2 metrics today, but it will misreport branch metadata in stored experiment payloads.)

Expected:
- Pass stringified keys (`{str(c.branch_id): "main" ...}`) so stored payload metadata is accurate.

Evidence:
- `retrieval_experiment.py:147` uses `c.branch_id` (UUID) as dict key; `qdrant_store.py:375` looks up by `branch_id_str = str(chunk.branch_id)`.

## Finding 5

Severity: Nit
Status: Open
Location: scripts/run_bge_retrieval_experiment.py:49-59

The live runner constructs `SentenceTransformersEmbeddingAdapter` without setting `revision`, so `revision` defaults to `"unspecified"` (`src/difflore/rag/embeddings.py:111`). The experiment collection fingerprint includes `revision`, so a later model weight update would keep the same collection name and metadata, weakening reproducibility of the BGE experiment.

Expected:
- Allow pinning a revision (for example a `--revision` CLI option passed into `SentenceTransformersEmbeddingAdapter`), or record the resolved local model commit/hash in the experiment metadata.

Evidence:
- `scripts/run_bge_retrieval_experiment.py:49-59` passes only `model_name`, `dimension`, `normalize_embeddings`, and optional `query_prefix`; no `revision`.
- `src/difflore/rag/embeddings.py:111` defaults `revision: str = "unspecified"`; `ExperimentCollectionConfig.to_dict()` includes `revision`.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — Strict Development vs Frozen Test Separation: PASS — tuning and selection still run only on `evals/datasets/m11_retrieval_dev.json`; frozen cases are used only for the final confirmation step; dev cases now have zero query overlap and zero expected-file overlap with all frozen benchmark cases.
- Work Item 2 — BGE Query Instruction & Embeddings: PASS — `BGE_QUERY_INSTRUCTION` is exported from `src/difflore/rag/embeddings.py:21`; the runner builds raw and instructed adapters with `query_prefix=BGE_QUERY_INSTRUCTION` and `SentenceTransformersEmbeddingAdapter(model_name=args.model, dimension=args.dimension, normalize_embeddings=True, revision=args.revision)`.
- Work Item 3 — 5-Configuration Retrieval & Fusion Comparison: PASS — `QdrantChunkStore.search_strategy()` (`src/difflore/rag/qdrant_store.py:599`) supports all 5 strategies; `search_strategy()` now validates the strategy name first (`:612-616`) and raises `ValidationError` for a missing `query_vector` on every non-`bm25_only` strategy (`:617-621`). Both variants compare all 5 configurations.
- Work Item 4 — Category Breakdown & Bootstrap Confidence Intervals: PASS — `candidate_recall_at_16` and `candidate_recall_at_16_ci_95` are computed per case (`src/difflore/eval/retrieval_experiment.py:218-237`) and aggregated in overall, per-category, and frozen confirmation metrics (`:168-177`). Offline report contains `70` occurrences of `candidate_recall_at_16`.
- Work Item 5 — Configurable Experiment Runner & Unit Tests: PASS — runner exposes `--offline`, live BGE adapter path, `--revision`, and dataset/model/top-k/candidate-k/warmup options; all tests pass. Live `BAAI/bge-small-en-v1.5` execution was still not run in this environment because `sentence-transformers` and the model weights are not installed/cached.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `129 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `136 passed, 1 skipped, 3 warnings in 20.17s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0; report JSON parses cleanly; `candidate_recall_at_16` present in all 5 configurations for both variants, in both `by_category` buckets, and in `frozen_confirmation.baseline_bm25.overall` and `frozen_confirmation.selected_configuration.overall`; example `raw_query` `bm25_only`: `recall_at_k=0.6417`, `candidate_recall_at_16=0.8667`.
- Dev dataset integrity probe -> 20 loaded cases, `missing: []` for all expected files and expected symbols, 20 unique queries.
- Dev vs frozen overlap probe (all frozen file paths including nested `input.trace[].arguments.file_path`) -> `file overlap with raw frozen all paths: []`, `query overlap: []`, `symbol overlap loaded: []`.
- `grep -n "branch_names" src/difflore/eval/benchmark.py src/difflore/eval/retrieval_experiment.py` -> both files use `{str(c.branch_id): "main" for c in chunks}`.

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `candidate_recall_at_16` and `candidate_recall_at_16_ci_95` are computed and reported for overall, both categories, and frozen confirmation; verified in code (`src/difflore/eval/retrieval_experiment.py:159-177`, `:218-237`) and in the offline report JSON (`70` occurrences), with strengthened test assertions at `tests/unit/test_m11_retrieval_experiment.py:222-231`.
- Finding 2 (from Round 1): Resolved — `DEV-SYM-002` is now `create_app` (`src/difflore/api/main.py`) and `DEV-SYM-008` is `LocalArtifactStorage` (`src/difflore/storage/local.py`); both files and symbols exist, and the overlap probe found zero file/query/symbol overlap with the frozen benchmark. Test now checks file-level disjointness at `tests/unit/test_m11_retrieval_experiment.py:163-172`.
- Finding 3 (from Round 1): Resolved — `search_strategy()` validates strategy membership first (`src/difflore/rag/qdrant_store.py:612-616`) and raises `ValidationError` for missing `query_vector` for all non-`bm25_only` strategies (`:617-621`); tests cover unsupported strategy and all 4 vector-dependent strategies (`tests/unit/test_m11_retrieval_experiment.py:121-131`).
- Finding 4 (from Round 1): Resolved — `branch_names` uses stringified keys in `src/difflore/eval/retrieval_experiment.py:147` and `src/difflore/eval/benchmark.py:144`, matching `str(chunk.branch_id)` lookup in `upsert_chunks()`.
- Finding 5 (from Round 1): Resolved — `--revision` option added (`scripts/run_bge_retrieval_experiment.py:36`) and passed to both raw and instructed `SentenceTransformersEmbeddingAdapter` instances (`:54`, `:61`).

### Findings

No open findings.
