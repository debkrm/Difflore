## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR1-eval-infrastructure
- **Scope / Findings Addressed:** Initial PR 1 implementation (`EVAL_METRICS_NOTES.md` §3 PR 1 — Evaluation Infrastructure)

### Completed Work
- `src/difflore/rag/embeddings.py`: Added `embed_documents(texts)` and first-class `query_prefix` / `document_prefix` / `normalization` / `revision` / `prefix_config()` support on `EmbeddingAdapter`, `HashEmbeddingAdapter`, `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, and `OpenAIEmbeddingAdapter`, keeping `embed_texts` as a backward-compatible alias. Updated `CachedEmbeddingAdapter` with role-separated cache keys (`emb:doc:...`, `emb:query:...`, `emb:...` for raw `embed_texts`) so query and document embeddings never collide.
- `src/difflore/rag/retrieval.py` & `src/difflore/rag/eval.py`: Updated document indexing paths (`RetrievalService.sync_repository_chunks`, `evaluate_retrieval_modes`) to call `embed_documents(...)`.
- `src/difflore/rag/qdrant_store.py`: Added `ExperimentCollectionConfig` hashing canonical experiment settings (`model_name`, `revision`, `dimension`, `prefix_config`, `corpus_snapshot`, `chunking_config`, `parser_version`, `normalization`, `distance_metric`) into deterministic collection IDs, and updated `QdrantChunkStore` to store/expose collection metadata and reject incompatible dimensions or metadata on existing collections.
- `src/difflore/eval/benchmark.py`: Updated `run_m10_retrieval_comparison()` and `run_m10_benchmark_suite()` to accept an injected `embedder: EmbeddingAdapter | None` without loading `.env`, use experiment-fingerprinted Qdrant collections, run warm-up queries, log and return per-query diagnostics (`bm25_rank`, `vector_rank`, `rrf_rank`, `candidate_recall_at_16`, `final_recall_at_8_rerank_off`, `final_recall_at_8_rerank_on`), and report separated `retrieval`, `reranking`, `end_to_end_rerank_off`, and `end_to_end_rerank_on` latencies (`mean_ms`, `p50_ms`, `p95_ms`, hardware, warm-up, candidate count).
- `scripts/run_eval_benchmark.py`: Added configurable evaluation runner injecting `create_embedding_adapter(get_settings())` (or `HashEmbeddingAdapter(dimension=64)` with `--offline`) into `run_m10_benchmark_suite()`.
- `tests/unit/test_embeddings_and_retrieval.py` & `tests/unit/test_m10_eval_finetuning.py`: Added unit tests for `embed_documents`/`embed_query` prefixing and Redis cache isolation, `ExperimentCollectionConfig` fingerprinting and incompatibility rejection, explicit `EmbeddingAdapter` injection, and diagnostic/latency output fields.
- `.agents/conversations/v1.1-PR1-eval-infrastructure/milestone.md`: Created PR 1 handoff contract from `EVAL_METRICS_NOTES.md`.

### Verification Checks Run
- `.venv/bin/ruff check src tests scripts/run_eval_benchmark.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/run_eval_benchmark.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `130 passed, 1 skipped, 3 warnings in 17.73s` (exit 0)
- `.venv/bin/python scripts/run_eval_benchmark.py --offline` -> exited 0 (`total_cases: 12`, `missing_files: []`, collection `m10_eval_c99af21965f16c52`, `M10-ARCH-001` `bm25_rank: 5`, `vector_rank: null`, `rrf_rank: 10`, `candidate_recall_at_16: 1.0`)

### Assumptions & Tradeoffs
- When `embedder` is omitted in `run_m10_retrieval_comparison()` / `run_m10_benchmark_suite()`, it defaults to `HashEmbeddingAdapter(dimension=64)` for backward compatibility without reading `.env`; CI tests and `--offline` explicitly pass `HashEmbeddingAdapter(dimension=64)`.
- Collection metadata compatibility is enforced per `QdrantClient` instance via an in-memory metadata registry alongside Qdrant's dense vector dimension check in `ensure_collection()`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR1-eval-infrastructure
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, and 5

### Completed Work
- `src/difflore/rag/qdrant_store.py` (Findings 1, 2, 4):
  - Persisted collection experiment metadata in a dedicated Qdrant collection (`_difflore_collection_metadata`) keyed by deterministic point UUID (`_metadata_point_id`), replacing the in-process `QdrantClient` attribute.
  - Updated `ensure_collection()` to reject existing collections that either lack persisted metadata when metadata is expected or have incompatible metadata, and to validate/enforce `distance_metric` (`cosine`, `dot`, `euclid`) on both creation and reopening.
  - Updated `QdrantChunkStore.__init__` so explicit `collection_name` is respected even when `experiment_config` is supplied, and explicit `embedding_dimension` / `distance_metric` conflicts with `experiment_config` raise `ValidationError`.
- `src/difflore/rag/parsers.py`, `src/difflore/rag/chunker.py`, `src/difflore/eval/benchmark.py` (Finding 3):
  - Added `get_parser_version()` (from installed `tree-sitter` package metadata) and `get_chunking_config()` (from chunker strategy and default fallback line/overlap parameters) and wired both into `ExperimentCollectionConfig` in `run_m10_retrieval_comparison()`.
- `scripts/run_eval_benchmark.py` (Finding 5):
  - Configured `logging.basicConfig(level=logging.INFO, ...)` in `main()` so `eval_diag` per-query diagnostics are emitted on `stderr` while keeping `stdout` clean JSON.
- `tests/unit/test_embeddings_and_retrieval.py` (Findings 1, 2, 4):
  - Added `test_persistent_qdrant_collection_metadata_survives_reopen` (closing and reopening a persistent `QdrantClient(path=...)` and verifying metadata persistence, mismatch rejection, and missing-metadata rejection) and `test_qdrant_distance_metric_and_explicit_constructor_validation`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts/run_eval_benchmark.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts/run_eval_benchmark.py` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `132 passed, 1 skipped, 3 warnings in 17.83s` (exit 0)
- `.venv/bin/python scripts/run_eval_benchmark.py --offline 2>&1 | grep -c "eval_diag"` -> `2` (exit 0)

### Assumptions & Tradeoffs
- Persisted collection metadata uses a companion Qdrant collection (`_difflore_collection_metadata`) with a 1D dummy vector so it works uniformly across `:memory:`, persistent local `QdrantClient(path=...)`, and Qdrant server deployments without polluting chunk search or `count()`.

### Known Issues / Notes for Reviewer
- None.
