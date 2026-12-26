# Milestone 3 Implementation Log

> Implementor-only file. Append `## Implementation Round <N>` below without altering prior rounds.

## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M03-hybrid-retrieval
- **Scope / Findings Addressed:** Initial milestone implementation for Milestone 3 (Embeddings, vector search, and hybrid retrieval).

### Completed Work
- `pyproject.toml`: Added `qdrant-client>=1.12,<2.0` to project dependencies and `[project.optional-dependencies] ml` for `sentence-transformers>=3.0,<5.0`.
- `src/difflore/core/config.py`: Added `qdrant_collection_name`, `embedding_dimension`, `retrieval_default_top_k`, `retrieval_context_char_budget`, `retrieval_cache_ttl_seconds`, and `embedding_cache_ttl_seconds`.
- `src/difflore/rag/embeddings.py`: Implemented `EmbeddingAdapter` interface with `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, `OpenAIEmbeddingAdapter` (optional hosted), `HashEmbeddingAdapter` (zero-dependency offline/test baseline), `CachedEmbeddingAdapter` (Redis cache), and `create_embedding_adapter`.
- `src/difflore/rag/qdrant_store.py`: Implemented `QdrantChunkStore` with named dense cosine vectors (`dense`), IDF-weighted BM25 sparse vectors (`bm25`) with camelCase/snake_case code tokenization, keyword + text payload indexes, metadata filtering (`repository_id`, `branch_id`, `branch_name`, `language`, `file_path_prefix`, `symbol_name`, `symbol_type`), and `vector`, `lexical`, and `hybrid` (Qdrant `Fusion.RRF`) search modes.
- `src/difflore/rag/retrieval.py`: Implemented `SimpleLexicalReranker`, `deduplicate_overlapping_chunks`, `assemble_context` (with character budget enforcement and canonical source citations), and `RetrievalService` (chunk embedding sync to Qdrant + Redis-cached hybrid retrieval).
- `src/difflore/api/deps.py`, `src/difflore/api/schemas.py`, `src/difflore/api/routes/v1/retrieval.py`, `src/difflore/api/routes/v1/router.py`: Added `POST /api/v1/retrieval/search` and `POST /api/v1/repositories/{repository_id}/embeddings/sync`.
- `evals/datasets/m03_retrieval_benchmark.json`, `src/difflore/rag/eval.py`, `docs/m03-retrieval-benchmark.md`: Added 8-case retrieval benchmark across all 5 required categories (`broad_architecture`, `exact_function_lookup`, `error_message_lookup`, `cross_file_data_flow`, `documentation_question`), evaluator comparing `vector`/`lexical`/`hybrid` modes, and benchmark report.
- `tests/unit/test_embeddings_and_retrieval.py`, `tests/integration/test_retrieval_benchmark_and_sync.py`, `tests/e2e/test_retrieval_api_e2e.py`: Added unit, integration, and e2e tests for embedding caching, Qdrant vector/lexical/hybrid search, metadata filters, reranking, deduplication, context budget/citations, benchmark evaluation, and API sync/search lifecycle.

### Verification Checks Run
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `64 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `34 passed, 1 warning in 0.69s` (exit 0)
- `.venv/bin/pytest tests -v` -> `45 passed, 1 skipped, 2 warnings in 4.00s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)
- Benchmark run (`evaluate_retrieval_modes` on `m03_retrieval_benchmark.json`, `top_k=5`) -> `vector: recall@5=0.625 mrr=0.4 exact_symbol_hit=0.5`, `lexical: recall@5=0.875 mrr=0.5729 exact_symbol_hit=0.5`, `hybrid: recall@5=1.0 mrr=0.7188 exact_symbol_hit=1.0`

### Assumptions & Tradeoffs
- `sentence-transformers` is declared under optional `[project.optional-dependencies] ml` to avoid pulling PyTorch into lightweight CI/dev environments; `HashEmbeddingAdapter` provides deterministic offline vectors for unit/integration/e2e tests, while `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, and `OpenAIEmbeddingAdapter` share the same `EmbeddingAdapter` interface.

### Known Issues / Notes for Reviewer
- `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` was skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were not set.
- Live `docker compose up --build` against the Qdrant container was not executed in this session (Docker socket is not exposed inside the agent sandbox).

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M03-hybrid-retrieval
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, 4, 5, 6, and 7.

### Completed Work
- `src/difflore/core/config.py`, `src/difflore/rag/embeddings.py`, `.env.example` (Findings 1, 5, 7):
  - Changed default `embedding_provider` to `"hash"` (zero-dependency 384-dim local adapter) so the default runtime and Docker Compose stack work out of the box without requiring `[ml]`; kept `sentence_transformers`, `ollama`, and `openai` behind `EmbeddingAdapter`.
  - Changed `Settings.embedding_dimension` to `int | None = None` (with empty-string-to-None normalization) and added `_DEFAULT_DIMENSIONS` (`hash: 384`, `sentence_transformers: 384`, `ollama: 768`, `openai: 1536`) plus `_validate_dimensions` in `SentenceTransformersEmbeddingAdapter`, `OllamaEmbeddingAdapter`, and `OpenAIEmbeddingAdapter`.
  - Updated `.env.example` with all M03 environment variables and provider documentation.
- `src/difflore/rag/eval.py`, `docs/m03-retrieval-benchmark.md` (Finding 2):
  - Updated `_list_eval_candidate_files` to use `git ls-files --cached --others --exclude-standard` and exclude `.agents/`, `.freebuff/`, `evals/`, `tests/`, and `docs/m03-retrieval-benchmark.md`.
  - Re-ran `evaluate_retrieval_modes` (`top_k=5`) and updated `docs/m03-retrieval-benchmark.md` with reproduced metrics (`vector`: Recall@5 `0.7500` / MRR `0.6875`, `lexical`: Recall@5 `1.0000` / MRR `0.8542`, `hybrid`: Recall@5 `1.0000` / MRR `0.9375`).
- `src/difflore/rag/retrieval.py` (Finding 3):
  - Added per-repository and global Redis retrieval cache generation keys (`ret_gen:<repo_id>`, `ret_gen:all`) bumped in `sync_repository_chunks` and included in `_retrieval_cache_key`, preventing stale cached search results after re-sync.
- `src/difflore/rag/qdrant_store.py` (Finding 4):
  - Normalized `file_path_prefix` on directory boundaries (`file_path == prefix or file_path.startswith(prefix.rstrip("/") + "/")`) and added iterative fetch-limit expansion in `search` so prefix-filtered queries return up to `top_k` results even when non-matching paths rank higher.
- `migrations/versions/0001_initial_schema.py` (Finding 6):
  - Reverted the two unrelated `op.create_index` line-wrapping edits.
- `tests/unit/test_embeddings_and_retrieval.py`, `tests/unit/test_config_and_logging.py`, `tests/integration/test_retrieval_benchmark_and_sync.py`:
  - Added tests for default `Settings()` embedding adapter, provider default dimensions (`ollama` 768, `openai` 1536), Ollama dimension mismatch error, boundary-aware `file_path_prefix` and `symbol_name` filters, Redis retrieval cache invalidation on re-sync, and benchmark corpus exclusion assertions; updated `test_settings_defaults_and_secret_masking` for the `"hash"` default.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `61 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `35 passed, 2 warnings in 0.72s` (exit 0)
- `.venv/bin/pytest tests -v` -> `47 passed, 1 skipped, 2 warnings in 3.55s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)
- Clean benchmark run (`evaluate_retrieval_modes`, `top_k=5`) -> `vector: recall@5=0.7500 mrr=0.6875 exact_symbol_hit=1.0000`, `lexical: recall@5=1.0000 mrr=0.8542 exact_symbol_hit=1.0000`, `hybrid: recall@5=1.0000 mrr=0.9375 exact_symbol_hit=1.0000`

### Assumptions & Tradeoffs
- `embedding_provider` defaults to `"hash"` for zero-dependency local/Docker execution; developers wanting dense neural embeddings can set `EMBEDDING_PROVIDER=sentence_transformers` (with `pip install -e ".[ml]"`) or `EMBEDDING_PROVIDER=ollama` (with `EMBEDDING_MODEL=nomic-embed-text`).

### Known Issues / Notes for Reviewer
- `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` was skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were not set.
- Live `docker compose up --build` against the Qdrant container was not executed in this session (Docker socket is not exposed inside the agent sandbox).

## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-26
- **Milestone:** M03-hybrid-retrieval
- **Scope / Findings Addressed:** Addresses Review Round 2 Finding 8 (Minor — exact filtered count in Qdrant prefix expansion).

### Completed Work
- `src/difflore/rag/qdrant_store.py`: Changed `self.client.count(..., exact=False)` to `exact=True` so `max_fetch` during iterative `file_path_prefix` expansion is never underestimated on live Qdrant servers.
- `tests/unit/test_embeddings_and_retrieval.py`: Added test coverage verifying `file_path_prefix` expansion returns the matching chunk even when `> top_k * 4` non-matching chunks are present.

### Verification Checks Run
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `61 files already formatted` (exit 0)
- `.venv/bin/pytest tests/unit -v` -> `35 passed, 2 warnings in 0.72s` (exit 0)
- `.venv/bin/pytest tests -v` -> `47 passed, 1 skipped, 2 warnings in 3.48s` (exit 0; skipped `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL` and `TEST_REDIS_URL` are unset)
- `docker compose config -q` -> valid configuration (exit 0)

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` was skipped because `TEST_DATABASE_URL` and `TEST_REDIS_URL` were not set.
