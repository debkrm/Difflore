# Milestone 3 Review Log

> Reviewer-only file. Append `## Review Round <N>` below after independently verifying `implementation.md` and Milestone 3 deliverables.

## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Generate embeddings for code and documentation chunks: PASS (service level) — `RetrievalService.sync_repository_chunks` embeds persisted `CodeChunk` rows in batches and upserts them; `EmbeddingAdapter` covers sentence-transformers, Ollama, OpenAI, and a deterministic hash baseline. Caveat: the default configured provider cannot embed in the default runtime or Docker images (Finding 1).
- Work item — Store vectors and metadata in Qdrant: PASS — `QdrantChunkStore.ensure_collection` creates named `dense` cosine + `bm25` sparse vectors and payload indexes; `upsert_chunks` stores chunk id, repository, branch, commit, path, symbol, language, line range, and content; verified against in-memory Qdrant in unit/integration/e2e tests. Live Qdrant server was not exercised (Docker socket unavailable).
- Work item — Qdrant BM25 text search over stored chunk payloads for exact identifiers, filenames, error messages, API names: PASS — IDF-weighted sparse `bm25` vector built by `tokenize_for_bm25` (exact identifiers plus camelCase/snake_case subtokens) and queried in `lexical` mode; unit tests match `verify_jwt_signature`.
- Work item — Combine dense vector and BM25 results with Qdrant hybrid query or RRF: PASS — hybrid mode uses `FusionQuery(fusion=Fusion.RRF)` with dense and sparse prefetches; unit and e2e tests pass.
- Work item — Optional reranking for the top candidate set: PASS — `SimpleLexicalReranker` is toggleable via `rerank` on `RetrievalService.search` and `POST /api/v1/retrieval/search`; unit test verifies ranking change.
- Work item — Deduplicate overlapping chunks and enforce context budgets: PASS — `deduplicate_overlapping_chunks` drops lower-scoring overlapping line ranges; `assemble_context` enforces `char_budget` and counts dropped chunks; unit test verifies both.
- Work item — Context assembler with file paths, line numbers, symbol names, and commit information: PASS — context headers use `[repo@commit] path:start-end (symbol, symbol_type)` and structured `ChunkCitation` carries repository, branch, commit SHA, path, symbol, line range, and score.
- Work item — Repository, branch, language, path, and symbol filters: PASS with defect — repository/branch/language/symbol filters are applied in Qdrant; `file_path_prefix` is post-filtered in Python with a fixed over-fetch cap and naive `startswith` matching (Minor Finding 4).
- Work item — Cache embedding requests and retrieval results in Redis where safe: FAIL — embedding cache is content-addressed and safe; retrieval cache has no invalidation on chunk sync/re-index and can serve stale chunks for the TTL (Minor Finding 3).
- Work item — Retrieval evaluation cases for broad architecture, exact function, error message, cross-file flow, documentation: PASS — `evals/datasets/m03_retrieval_benchmark.json` has 8 cases covering all five required categories.
- Deliverable — Retrieval service with vector, lexical, and hybrid modes: PASS — `QdrantChunkStore.search` and `RetrievalService.search` plus `POST /api/v1/retrieval/search`; unit/integration/e2e tests cover all three modes.
- Deliverable — RAG context builder with citations: PASS — `AssembledContext` with `ChunkCitation` list and budget enforcement; e2e asserts citation line range and context header.
- Deliverable — Retrieval benchmark and quality report: FAIL — the evaluator indexes the benchmark dataset file and handoff/review documents that contain the test queries and answers, and the documented lexical MRR does not reproduce against the current tree (Major Finding 2).
- Exit criterion — `/ask` can retrieve relevant source material for the benchmark questions: PASS (retrieval layer; `/ask` is M04 scope) — `RetrievalService.search`/API returns relevant files for benchmark cases; benchmark validity caveat in Finding 2.
- Exit criterion — Answers cite repository, file path, and line range: PASS for retrieval output — every `RetrievedChunk` and `ChunkCitation` includes repository, branch, commit SHA, file path, and start/end lines; e2e asserts `calc.py:1-4`.
- Exit criterion — Exact symbol searches are not degraded by semantic search: PASS with caveat — observed exact-symbol hit rate is 1.0 in hybrid vs 0.5 in vector-only and exact identifiers are preserved in BM25 tokenization; benchmark contamination is tracked in Finding 2.
- Scope / free-build / secrets guardrails: PASS — no M04+ surfaces (no Discord `/ask`, no agent/tools, no mutations), Qdrant and optional hosted embeddings stay behind adapter interfaces, no secrets committed. Formatting-only edits to the M01 migration touched unrelated code (Nit Finding 6).

### Independent Verification Runs
- `.venv/bin/pytest tests -q` -> `45 passed, 1 skipped, 2 warnings in 3.05s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `64 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0, no output
- `docker info` -> exit 1 (Docker daemon/socket unavailable; live Compose stack and live Qdrant not run)
- Benchmark run (`evaluate_retrieval_modes(Path('.').resolve(), 'evals/datasets/m03_retrieval_benchmark.json', top_k=5)`) -> `vector: recall@5=0.625, mrr=0.4, exact_symbol_hit_rate=0.5`; `lexical: recall@5=0.875, mrr=0.5563, exact_symbol_hit_rate=0.5`; `hybrid: recall@5=1.0, mrr=0.7188, exact_symbol_hit_rate=1.0` (two consecutive runs produced identical values; lexical MRR differs from `0.5729` in `docs/m03-retrieval-benchmark.md`)
- Temp inline check of `build_repo_chunks_for_eval(Path('.').resolve())` -> corpus roots `src: 235, .agents: 136, tests: 89, docs: 34, MILESTONES.md: 21, evals: 13, ...`; `evals/datasets/m03_retrieval_benchmark.json` produced 4 indexed chunks
- Temp inline hybrid search for benchmark case `arch-01` -> top result `['evals/datasets/m03_retrieval_benchmark.json', 'src/difflore/worker/queue.py', 'docker-compose.yml', 'src/difflore/worker/tasks.py', '.agents/conversations/M01-backend-foundation/implementation.md']`
- Temp inline check `create_embedding_adapter(Settings()).embed_query('hello')` -> `provider: sentence_transformers adapter: SentenceTransformersEmbeddingAdapter dim: 384`; `embed failed: ServiceUnavailableError sentence-transformers is not installed; install difflore[ml] or use ollama/hash`
- `git status --short` -> only the M03 modified/new files plus `.agents/conversations/M03-hybrid-retrieval/`; reviewer created only this `review.md`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/core/config.py:47-49; docker/Dockerfile.api:12-13; docker/Dockerfile.worker:15-16; docker-compose.yml:44-63, 90-109; src/difflore/rag/embeddings.py:245-255

The default runtime configuration cannot generate embeddings, so the default stack cannot sync embeddings or run vector/hybrid retrieval. `Settings.embedding_provider` defaults to `sentence_transformers` (and `.env.example` sets the same), but `sentence-transformers` is only in the optional `ml` extra; both Docker images run `pip install .` without `[ml]`, and `docker-compose.yml` does not override `EMBEDDING_PROVIDER`. In the project virtualenv, `create_embedding_adapter(Settings()).embed_query("hello")` raises `ServiceUnavailableError`. `POST /api/v1/repositories/{id}/embeddings/sync` and `POST /api/v1/retrieval/search` with `mode` `vector`/`hybrid` therefore fail with the documented default setup, and the e2e test masks this by forcing `embedding_provider = "hash"`. Switching to Ollama also does not work with defaults because `embedding_dimension` defaults to `384` while `nomic-embed-text` returns 768-dimensional vectors (Minor Finding 5).

Expected:
- Per AGENTS.md §5 (Free-Build Rule) and MILESTONES.md §3, the core retrieval workflow must run locally with the default local embedding adapter without manual undocumented setup. Either install the local Sentence Transformers dependency (or a CPU-appropriate variant) in the API/worker images and document the extra, or change the default to a local adapter that is installed by default, with matching embedding dimension. Add a test that exercises the default configured adapter path or at least fails fast with a clear startup/readiness error when the configured provider is unavailable.

Evidence:
- `src/difflore/core/config.py:47`: `embedding_provider: str = Field(default="sentence_transformers")`; `.env.example:25-26` sets `EMBEDDING_PROVIDER=sentence_transformers`.
- `docker/Dockerfile.api:13` and `docker/Dockerfile.worker:16`: `pip install --no-cache-dir .` (no `[ml]` extra); `docker-compose.yml` api/worker `environment` has no `EMBEDDING_PROVIDER`.
- Temp run output: `embed failed: ServiceUnavailableError sentence-transformers is not installed; install difflore[ml] or use ollama/hash`.
- `tests/e2e/test_retrieval_api_e2e.py:98-99` sets `tmp_settings.embedding_provider = "hash"`, so the default provider path is untested.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/rag/eval.py:45-77, 101-113; docs/m03-retrieval-benchmark.md:17-20; evals/datasets/m03_retrieval_benchmark.json

The retrieval benchmark evaluates against the live working tree and indexes the benchmark dataset itself, the M03 quality report, test files, and `.agents/` handoff/review documents that contain the query strings and expected answers. Because the dataset JSON contains every query and expected symbol/path, the evaluator retrieves its own test cases: for `arch-01`, the top hybrid result is `evals/datasets/m03_retrieval_benchmark.json` itself. The corpus also includes untracked/ignored files (`.agents`, `.freebuff`) that production indexing would not index, and changes whenever docs or reviews are added, so the documented numbers are not reproducible (`docs/m03-retrieval-benchmark.md:20` reports lexical MRR `0.5729`, but two current runs give `0.5563`).

Expected:
- Evaluate over a controlled, git-tracked repository corpus that excludes the benchmark dataset, the benchmark report, `.agents/`, and other non-source/answer-bearing files (or pin the evaluation snapshot to a commit and exclude untracked/ignored paths). Re-run the benchmark and update `docs/m03-retrieval-benchmark.md` with the reproduced numbers. Add a regression check that the benchmark corpus does not contain expected answer text or the dataset file.

Evidence:
- `src/difflore/rag/eval.py:45`: `for abs_path in sorted(repo_root.rglob("*")):` walks the whole tree, filtering only by `should_ignore_path` (which does not exclude `evals/`, `.agents/`, `.freebuff`, or `docs/m03-retrieval-benchmark.md`).
- Temp run output: `dataset chunks present: 4`, `eval.py chunks present: 4`; corpus roots `evals: 13`, `.agents: 136`, `docs: 34`, `tests: 89`.
- Temp hybrid search for `arch-01`: top result `evals/datasets/m03_retrieval_benchmark.json`.
- Benchmark run output: `lexical ... mrr=0.5563` vs `docs/m03-retrieval-benchmark.md:20` `| lexical | 8 | 0.8750 | 0.5729 | 0.5000 |`.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/rag/retrieval.py:232-254, 255-274, 276-351

Retrieval results are cached in Redis keyed only by query, mode, top_k, rerank, char_budget, filters, and embedder model name. `sync_repository_chunks` deletes and re-upserts Qdrant points but never invalidates cached retrieval entries, and the cache key contains no repository/branch/commit version. After a repository is re-indexed or re-synced, searches can return stale chunks (old content, line ranges, or commits) for up to `retrieval_cache_ttl_seconds` (default 300 s). The work item requires caching "where safe".

Expected:
- Invalidate repository retrieval cache entries on sync/re-index, or include an index version/generation (for example repository `updated_at`/commit or a version counter bumped on sync) in the cache key. Add an integration test that syncs, caches, changes chunks, re-syncs, and verifies fresh results.

Evidence:
- `src/difflore/rag/retrieval.py:255-273`: `_retrieval_cache_key` hashes `q`, `mode`, `top_k`, `rerank`, `char_budget`, `filters`, `model` only.
- `src/difflore/rag/retrieval.py:232-253`: `sync_repository_chunks` calls `delete_repository_branch` and `upsert_chunks` without touching cache keys.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/rag/qdrant_store.py:244, 270-303

`file_path_prefix` is not part of the Qdrant filter. It is applied after retrieval with `file_path.startswith(prefix)` after over-fetching `top_k * 3` (hybrid prefetch `max(fetch_limit * 2, 20)`). If more than the over-fetch limit of non-matching paths rank above matching paths, the call can return fewer than `top_k` results, or none, even when enough matching chunks exist. The prefix check is also a raw string prefix, so `src/auth` matches `src/authority.py`.

Expected:
- Apply a path prefix condition in the Qdrant filter (or iterate/raise the fetch limit until enough results), and normalize prefix matching on a directory boundary (`prefix.rstrip("/") + "/"`) or document exact semantics. Add unit tests for path prefix and symbol filters.

Evidence:
- `src/difflore/rag/qdrant_store.py:244`: `fetch_limit = top_k * 3 if filters and filters.file_path_prefix else top_k`.
- `src/difflore/rag/qdrant_store.py:293-298`: `prefix = filters.file_path_prefix if filters else None` and `if prefix and not file_path.startswith(prefix): continue`.
- `_build_filter` at lines 213-231 maps only `repository_id`, `branch_id`, `branch_name`, `language`, `symbol_name`, `symbol_type`; `file_path_prefix` is absent.

## Finding 5

Severity: Minor
Status: Open
Location: src/difflore/rag/embeddings.py:252-255, 265; src/difflore/core/config.py:49

`create_embedding_adapter` passes `cfg.embedding_dimension` (default 384) to `OllamaEmbeddingAdapter`, overriding that adapter's own `dimension=768` default. Enabling `EMBEDDING_PROVIDER=ollama` with the documented `.env.example` values creates the Qdrant collection for 384 dimensions while `nomic-embed-text` returns 768-dimension vectors, so `upsert_chunks` fails with a dimension mismatch. The same issue applies to the OpenAI adapter default of 1536 unless the user overrides `EMBEDDING_DIMENSION`.

Expected:
- Derive or validate the dimension per provider (for example provider/model-specific defaults when `EMBEDDING_DIMENSION` is not explicitly set, or validate returned vector length against `embedding_dimension` before upserting). Add a test covering the Ollama adapter dimension selection or mismatch error.

Evidence:
- `src/difflore/rag/embeddings.py:251-255`: `inner = OllamaEmbeddingAdapter(base_url=cfg.ollama_base_url, model_name=cfg.embedding_model, dimension=cfg.embedding_dimension)` while `OllamaEmbeddingAdapter.__init__` defaults to `dimension: int = 768` (line 121).
- `src/difflore/core/config.py:49`: `embedding_dimension: int = Field(default=384, ge=16)`.
- No length validation exists in `OllamaEmbeddingAdapter.embed_texts` beyond `len(vectors) != len(texts)`.

## Finding 6

Severity: Nit
Status: Open
Location: migrations/versions/0001_initial_schema.py:249-251, 373-375

The M03 diff reflows two pre-existing `op.create_index` calls in the M01 migration without any schema change. This is unrelated to the milestone and conflicts with AGENTS.md §3 (surgical changes: do not reformat adjacent code).

Expected:
- Keep unrelated prior migration formatting unchanged unless the formatter/CI requires the change.

Evidence:
- `git diff -- migrations/versions/0001_initial_schema.py` shows only line wrapping of `ix_indexing_jobs_rq_job_id` and `ix_audit_events_request_id`.

## Finding 7

Severity: Nit
Status: Open
Location: .env.example:20-26

`.env.example` does not document the new M03 environment variables (`QDRANT_COLLECTION_NAME`, `EMBEDDING_DIMENSION`, `RETRIEVAL_DEFAULT_TOP_K`, `RETRIEVAL_CONTEXT_CHAR_BUDGET`, `RETRIEVAL_CACHE_TTL_SECONDS`, `EMBEDDING_CACHE_TTL_SECONDS`), and it keeps `EMBEDDING_PROVIDER=sentence_transformers` without noting the required `[ml]` extra.

Expected:
- Add placeholder entries for the new settings with local/free-build commentary consistent with AGENTS.md §6 (placeholders only, no secrets).

Evidence:
- `.env.example` ends at `ARTIFACT_STORAGE_PATH=./artifacts`; grep for `EMBEDDING_DIMENSION`, `RETRIEVAL_`, `QDRANT_COLLECTION_NAME` returns no matches.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Generate embeddings for code and documentation chunks: PASS — `create_embedding_adapter` now selects per-provider default dimensions (`hash` 384, `sentence_transformers` 384, `ollama` 768, `openai` 1536); default `Settings()` returns a working `HashEmbeddingAdapter` (dimension 384), so the local/free-build default workflow runs without optional packages. Dimension validation is applied in the sentence-transformers, Ollama, and OpenAI adapters.
- Work item — Store vectors and metadata in Qdrant: PASS — unchanged `QdrantChunkStore` schema and upsert path with dense + BM25 sparse vectors and full payload metadata; verified by unit/integration/e2e tests against in-memory Qdrant.
- Work item — Qdrant BM25 text search over stored chunk payloads for exact identifiers, filenames, error messages, API names: PASS — unchanged `lexical` mode with code-aware tokenization and IDF sparse vectors; tests pass.
- Work item — Combine dense vector and BM25 results with Qdrant hybrid query or RRF: PASS — unchanged `FusionQuery(fusion=Fusion.RRF)` hybrid path; tests pass.
- Work item — Optional reranking for the top candidate set: PASS — unchanged `SimpleLexicalReranker` with `rerank` toggle; unit test passes.
- Work item — Deduplicate overlapping chunks and enforce context budgets: PASS — unchanged dedup + budget enforcement; unit test passes.
- Work item — Context assembler with file paths, line numbers, symbol names, and commit information: PASS — unchanged context header and `ChunkCitation` fields; e2e assertion passes.
- Work item — Repository, branch, language, path, and symbol filters: PASS — `file_path_prefix` now matches on directory boundaries (`file_path == prefix` or `startswith(prefix.rstrip("/") + "/")`) with iterative fetch expansion up to the filtered point count; unit tests cover prefix and symbol filters; temp check with 60 higher-ranked non-matching chunks returned the matching `src/auth/tokens.py`. Residual approximate-count ceiling tracked in Minor Finding 8.
- Work item — Cache embedding requests and retrieval results in Redis where safe: PASS — embedding cache unchanged; retrieval cache key now includes per-repository/global generation (`ret_gen:<repo_id>`, `ret_gen:all`) bumped by `sync_repository_chunks`, preventing stale results after re-sync. Integration test verifies cache invalidation on re-sync returns updated content.
- Work item — Retrieval evaluation cases for broad architecture, exact function, error message, cross-file flow, documentation: PASS — 8 cases covering all five categories.
- Deliverable — Retrieval service with vector, lexical, and hybrid modes: PASS — service + API endpoints with passing unit/integration/e2e tests.
- Deliverable — RAG context builder with citations: PASS — `AssembledContext` + `ChunkCitation` verified by unit and e2e tests.
- Deliverable — Retrieval benchmark and quality report: PASS — evaluator now uses a controlled git-tracked candidate list excluding `evals/`, `tests/`, `.agents/`, `.freebuff/`, and the benchmark report; benchmark reruns reproduce the documented metrics exactly (`vector` 0.7500 / 0.6875 / 1.0000, `lexical` 1.0000 / 0.8542 / 1.0000, `hybrid` 1.0000 / 0.9375 / 1.0000) and did not include the dataset or excluded roots.
- Exit criterion — `/ask` can retrieve relevant source material for the benchmark questions: PASS (retrieval layer; `/ask` is M04 scope) — clean benchmark confirms all modes retrieve expected files; hybrid Recall@5 1.0000.
- Exit criterion — Answers cite repository, file path, and line range: PASS — every retrieved result and citation carries repository, branch, commit SHA, file path, and line range; e2e asserts `calc.py:1-4`.
- Exit criterion — Exact symbol searches are not degraded by semantic search: PASS — exact symbol hit rate 1.0000 across all modes on the clean corpus; hybrid Recall@5/MRR exceed vector-only.
- Scope / free-build / secrets guardrails: PASS — no M04+ surfaces, no paid dependencies; default stack uses local zero-dependency adapter; optional adapters remain behind the shared interface; no secrets committed; prior unrelated migration formatting change reverted.

### Independent Verification Runs
- `.venv/bin/pytest tests -q` -> `47 passed, 1 skipped, 2 warnings in 2.59s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `61 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0, no output
- `git diff HEAD -- migrations/versions/0001_initial_schema.py | wc -l` -> `0`
- Benchmark run (`evaluate_retrieval_modes(Path('.').resolve(), 'evals/datasets/m03_retrieval_benchmark.json', top_k=5)`) -> `vector: recall_at_k=0.75, mrr=0.6875, exact_symbol_hit_rate=1.0`; `lexical: recall_at_k=1.0, mrr=0.8542, exact_symbol_hit_rate=1.0`; `hybrid: recall_at_k=1.0, mrr=0.9375, exact_symbol_hit_rate=1.0`; repeated run produced identical values (`deterministic: True`)
- Temp inline check of `build_repo_chunks_for_eval` -> `dataset present: False`, `report present: False`, `excluded roots present: []`, `src count: 45`
- Temp inline check `create_embedding_adapter(Settings()).embed_query('hello')` -> `default adapter: HashEmbeddingAdapter 384 384`; `ollama dim: 768`; `openai dim: 1536`
- Temp inline prefix filter check with 60 higher-ranked `other/file*.py` chunks and one `src/auth/tokens.py` chunk -> hybrid with `file_path_prefix='src/auth'` returns `['src/auth/tokens.py']`; lexical with `file_path_prefix='src/auth/'` returns `['src/auth/tokens.py']`
- `git status --short` -> only the M03 modified/new files plus `.agents/conversations/M03-hybrid-retrieval/`; reviewer created only this round in `review.md`
- Live Docker Compose stack and live Qdrant server were not run in this session (Docker socket unavailable)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — default `Settings().embedding_provider` is now `"hash"` (`src/difflore/core/config.py:47`); `create_embedding_adapter(Settings()).embed_query("hello")` returns a 384-length vector; `.env.example` documents provider options and the `[ml]` extra for `sentence_transformers`; unit test `test_create_embedding_adapter_validates_provider` covers the default adapter.
- Finding 2 (from Round 1): Resolved — `_list_eval_candidate_files` uses `git ls-files --cached --others --exclude-standard` and excludes `.agents/`, `.freebuff/`, `evals/`, `tests/`, and `docs/m03-retrieval-benchmark.md` (`src/difflore/rag/eval.py:42-81`); temp check confirms dataset/report/excluded roots are absent from the corpus; benchmark rerun matches `docs/m03-retrieval-benchmark.md` numbers exactly; integration test asserts corpus exclusions.
- Finding 3 (from Round 1): Resolved — `sync_repository_chunks` bumps `ret_gen:<repo_id>` and `ret_gen:all` (`src/difflore/rag/retrieval.py:253,266-276`) and `_retrieval_cache_key` includes the generation (`:296`); `test_retrieval_cache_invalidated_on_resync` verifies cached search returns `v1` before re-sync and `v2` after re-sync with `cached is False`.
- Finding 4 (from Round 1): Resolved — `QdrantChunkStore.search` matches prefixes on directory boundaries and expands fetch limits iteratively (`src/difflore/rag/qdrant_store.py:239-360`); unit test asserts `src/auth` matches `src/auth/tokens.py` and not `src/authority.py`; temp check with 60 higher-ranked non-matching chunks returns the matching file. Residual `count(exact=False)` ceiling tracked in Finding 8.
- Finding 5 (from Round 1): Resolved — `_DEFAULT_DIMENSIONS` and `_validate_dimensions` added in `src/difflore/rag/embeddings.py:238-258`; temp check gives Ollama 768 and OpenAI 1536 defaults; `test_ollama_adapter_raises_on_dimension_mismatch` passes.
- Finding 6 (from Round 1): Resolved — migration diff against HEAD is empty (`0` lines); `git status` no longer lists `migrations/versions/0001_initial_schema.py`.
- Finding 7 (from Round 1): Resolved — `.env.example` now documents `QDRANT_COLLECTION_NAME`, `EMBEDDING_PROVIDER` options, `EMBEDDING_DIMENSION`, `RETRIEVAL_DEFAULT_TOP_K`, `RETRIEVAL_CONTEXT_CHAR_BUDGET`, `RETRIEVAL_CACHE_TTL_SECONDS`, and `EMBEDDING_CACHE_TTL_SECONDS`.

### Findings

## Finding 8

Severity: Minor
Status: Open
Location: src/difflore/rag/qdrant_store.py:305-311, 345-351

The iterative `file_path_prefix` expansion caps `max_fetch` using `self.client.count(..., exact=False)`. On a Qdrant server, an approximate count can underestimate the number of filtered points, so the loop can stop before enough prefix-matching points are fetched and return fewer than `top_k` results. The local in-memory tests use exact counts, so this path is not covered.

Expected:
- Use `exact=True` for the filtered count, or bound the loop by the unfiltered collection count, or continue until `_run_query` returns fewer than the requested limit. Add a test with a non-exact count or a prefix-matching chunk ranked beyond the initial fetch window if feasible.

Evidence:
- `src/difflore/rag/qdrant_store.py:305-311`: `total_points = self.client.count(collection_name=..., count_filter=q_filter, exact=False).count`; `max_fetch = max(total_points, top_k)`.
- `src/difflore/rag/qdrant_store.py:345-351`: loop breaks when `fetch_limit >= max_fetch` or `len(points) < fetch_limit`.
