## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — Explicit `EmbeddingAdapter` Injection: PASS — `run_m10_retrieval_comparison()` and `run_m10_benchmark_suite()` accept `embedder: EmbeddingAdapter | None` without loading `.env`; `tests/unit/test_m10_eval_finetuning.py` passes `HashEmbeddingAdapter(dimension=64)` explicitly; `scripts/run_eval_benchmark.py` injects `create_embedding_adapter(get_settings())` (or `HashEmbeddingAdapter(dimension=64)` with `--offline`).
- Work Item 2 — Explicit Query/Document Interface: PASS — `embed_documents(texts)` and `embed_query(text)` are on `EmbeddingAdapter`, all adapters accept `query_prefix`/`document_prefix`, and `CachedEmbeddingAdapter` uses role-separated keys (`emb:doc:...`, `emb:query:...`, raw `emb:...`); document indexing paths call `embed_documents`.
- Work Item 3 — Full Experiment-Fingerprinted Qdrant Collections: FAIL — fingerprinting and collection naming are implemented, but the stored metadata and incompatibility guard are only kept in memory on the `QdrantClient` instance and are lost across clients/processes; an incompatible config is silently accepted on an existing persistent collection. See Finding 1.
- Work Item 4 — Diagnostic & Latency Instrumentation: PASS — per-query `bm25_rank`, `vector_rank`, `rrf_rank`, `candidate_recall_at_16`, `final_recall_at_8_rerank_off`, `final_recall_at_8_rerank_on` are logged and returned; `retrieval`, `reranking`, `end_to_end_rerank_off`, `end_to_end_rerank_on` latencies include `mean_ms`, `p50_ms`, `p95_ms`, hardware, warm-up, and candidate count. Minor logging visibility issue in Finding 5.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `126 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `130 passed, 1 skipped, 3 warnings in 15.51s` (exit 0)
- `.venv/bin/pytest -q tests/unit/test_m10_eval_finetuning.py tests/unit/test_embeddings_and_retrieval.py` -> `12 passed, 1 warning in 2.35s` (exit 0)
- `.venv/bin/python scripts/run_eval_benchmark.py --offline` -> exited 0; returned `total_cases: 12`, `missing_files: []`, fingerprinted collection `m10_eval_5b7b91ff558d2d5f` with full metadata, per-query diagnostics, and separated latency sections.
- Temporary persistent-Qdrant probe in `/tmp` (project tree untouched): created collection `difflore_exp_76281b9557c1c649` with `chunking_config={'strategy':'a'}`, closed the client, reopened a new `QdrantClient(path=...)`, called `ensure_collection()` with `chunking_config={'strategy':'b'}` -> `NO ERROR on reopened collection with incompatible metadata; metadata now reports: {'strategy': 'b'}`.
- `.venv/bin/python scripts/run_eval_benchmark.py --offline 2>&1 | grep -c "eval_diag"` -> `0`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/rag/qdrant_store.py:159-207

Collection experiment metadata is stored only in an ad-hoc attribute (`_difflore_collection_metadata`) on the in-process `QdrantClient` Python object. It is not persisted in Qdrant or on disk. When the collection is reopened with a new client or in another process, `existing_meta` is `None`, so `ensure_collection()` silently adopts the new config into the registry without checking the existing collection's config. If writing the private attribute fails, `except Exception: pass` disables the metadata guard silently. This fails Work Item 3's requirement to store the full configuration as metadata and guard against mixing incompatible vector spaces or configurations.

Expected:
- Persist the full experiment configuration metadata somewhere any client/process sharing the collection can read it (for example a dedicated metadata point or companion collection), and compare it to the incoming configuration before accepting an existing collection.
- Reject an existing collection whose stored metadata is missing or incompatible instead of adopting the new configuration.

Evidence:
- `_get_client_metadata_registry()` (lines 159-167) reads/writes `self.client._difflore_collection_metadata` and swallows assignment errors.
- Lines 205-206: `if existing_meta is None and self.collection_metadata is not None: registry[self.collection_name] = dict(self.collection_metadata)`.
- Persistent-Qdrant probe above: an incompatible config did not raise and overwrote the reported metadata.
- The added test (`tests/unit/test_embeddings_and_retrieval.py:383-403`) only reuses the same in-memory `QdrantClient` instance, so it does not cover client restart or server Qdrant.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/rag/qdrant_store.py:106, 209-220

`distance_metric` is included in the experiment fingerprint and metadata, but `create_collection()` always hardcodes `models.Distance.COSINE` and never validates the configured value. A config with a non-cosine `distance_metric` gets a distinct collection name and metadata claiming that metric while Qdrant actually builds a cosine collection.

Expected:
- Create the collection with the configured distance metric, or reject any value other than `"cosine"` with `ValidationError`.

Evidence:
- `distance_metric: str = "cosine"` at line 106 and `"distance_metric": self.distance_metric` in `to_dict()` at line 119.
- `distance=models.Distance.COSINE` hardcoded at line 214.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/eval/benchmark.py:123-124

`chunking_config` and `parser_version` in the experiment fingerprint are hardcoded literals (`{"strategy": "tree_sitter_with_text_fallback"}` and `"tree-sitter-v1"`) rather than values derived from the chunker/parser actually used by `build_repo_chunks_for_eval()`. If the chunker or parser changes without updating these literals, the fingerprint metadata is inaccurate.

Expected:
- Derive these fingerprint fields from the actual chunker/parser configuration or a shared version constant.

Evidence:
- `chunking_config={"strategy": "tree_sitter_with_text_fallback"}` and `parser_version="tree-sitter-v1"` at lines 123-124; `build_repo_chunks_for_eval(repo_root)` is called at line 115 without supplying or reading any parser/chunking version.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/rag/qdrant_store.py:146-152

`QdrantChunkStore.__init__` silently overrides explicit constructor arguments when `experiment_config` is supplied: an explicitly passed `collection_name="difflore_chunks"` is replaced by the experiment-derived name, and an explicitly passed `embedding_dimension` is ignored in favor of `experiment_config.dimension`. A conflicting dimension is not reported.

Expected:
- Use `experiment_config.collection_name()` only when the caller did not set a collection name (for example make `collection_name: str | None = None`), and raise `ValidationError` when an explicit `embedding_dimension` conflicts with `experiment_config.dimension`.

Evidence:
- Lines 146-149 override `collection_name == "difflore_chunks"`.
- Lines 150-152 always take `experiment_config.dimension` when `experiment_config is not None`.

## Finding 5

Severity: Minor
Status: Open
Location: scripts/run_eval_benchmark.py:14-42, src/difflore/eval/benchmark.py:269-277

Per-query diagnostics are logged only through `logger.info(...)`, but the new configurable runner does not configure logging. Running the runner therefore emits no `eval_diag` log lines, so the Work Item 4 "Log ... per-query ..." behavior is not observable from the evaluation entrypoint.

Expected:
- Configure INFO logging in `scripts/run_eval_benchmark.py` (or otherwise ensure the runner emits the diagnostic logs) so both logged and returned diagnostics are available.

Evidence:
- `logger.info("eval_diag case=%s ...")` at `src/difflore/eval/benchmark.py:269-277`.
- `scripts/run_eval_benchmark.py` imports only `get_settings`, `run_m10_benchmark_suite`, `HashEmbeddingAdapter`, and `create_embedding_adapter`; no logging setup.
- `.venv/bin/python scripts/run_eval_benchmark.py --offline 2>&1 | grep -c "eval_diag"` -> `0`.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — Explicit `EmbeddingAdapter` Injection: PASS — `run_m10_retrieval_comparison()` and `run_m10_benchmark_suite()` accept `embedder: EmbeddingAdapter | None` without loading `.env`; tests and `--offline` pass `HashEmbeddingAdapter(dimension=64)` explicitly; `scripts/run_eval_benchmark.py` injects `create_embedding_adapter(get_settings())` (or `HashEmbeddingAdapter(dimension=64)` with `--offline`).
- Work Item 2 — Explicit Query/Document Interface: PASS — `embed_documents(texts)` and `embed_query(text)` apply role prefixes; adapters accept `query_prefix`/`document_prefix`; `CachedEmbeddingAdapter` uses role-separated cache keys (`emb:doc:...`, `emb:query:...`, raw `emb:...`); document indexing paths call `embed_documents`.
- Work Item 3 — Full Experiment-Fingerprinted Qdrant Collections: PASS — experiment config metadata is persisted in Qdrant in the `_difflore_collection_metadata` companion collection and survives client reopen; incompatible or missing metadata is rejected; `distance_metric` is validated and applied to collection creation and reopen checks; chunking/parser fingerprint values are derived from `get_chunking_config()` and `get_parser_version()`.
- Work Item 4 — Diagnostic & Latency Instrumentation: PASS — per-query `bm25_rank`, `vector_rank`, `rrf_rank`, `candidate_recall_at_16`, `final_recall_at_8_rerank_off`, `final_recall_at_8_rerank_on` are logged and returned; separated retrieval/reranking/end-to-end latencies include `mean_ms`, `p50_ms`, `p95_ms`, hardware, warm-up, and candidate count; runner emits diagnostic logs on stderr while keeping JSON clean on stdout.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `126 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `132 passed, 1 skipped, 3 warnings in 14.25s` (exit 0)
- `.venv/bin/python scripts/run_eval_benchmark.py --offline` -> exit 0; `eval_diag` log lines: `2`; collection `m10_eval_32c4ea4f19b86cc8`; metadata reports `chunking_config: {"strategy": "tree_sitter_with_text_fallback", "fallback_max_lines": 120, "fallback_overlap_lines": 20}` and `parser_version: "tree-sitter-0.27.0"`; stdout JSON parses cleanly.
- Temporary persistent-Qdrant probe in `/tmp` (project tree untouched): created `difflore_exp_f32c8498fb12f2a8` with `chunking_config={'strategy':'a'}`, closed client, reopened new `QdrantClient(path=...)` -> `cfg_b` rejected with `ValidationError: Qdrant collection metadata mismatch; incompatible experiment configs`; same `cfg_a` reopened successfully with persisted `{'strategy': 'a'}`; pre-existing plain collection without metadata opened with metadata expected -> `ValidationError: Existing Qdrant collection has no persisted experiment metadata`; `distance_metric="dot"` config -> collection distance reported as `Dot`.

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — metadata is persisted in Qdrant (`_write_persisted_metadata`/`_read_persisted_metadata`), and persistent client reopen rejects incompatible or missing metadata as verified above.
- Finding 2 (from Round 1): Resolved — `ExperimentCollectionConfig.__post_init__` validates `distance_metric` (`cosine`, `dot`, `euclid`), creation uses `_DISTANCE_METRICS[self.distance_metric]`, existing collection distance is checked, and a `dot` probe created a Dot collection.
- Finding 3 (from Round 1): Resolved — `get_chunking_config()` and `get_parser_version()` are wired into `run_m10_retrieval_comparison()`; offline report metadata shows the derived strategy/fallback values and installed `tree-sitter-0.27.0` version.
- Finding 4 (from Round 1): Resolved — explicit `collection_name="difflore_chunks"` is preserved with `experiment_config`; conflicting explicit `embedding_dimension` or `distance_metric` raises `ValidationError`; covered by passing test.
- Finding 5 (from Round 1): Resolved — `scripts/run_eval_benchmark.py` configures INFO logging in `main()`; independent run emitted 2 `eval_diag` lines on stderr with stdout JSON still valid.

### Findings

No open findings.
