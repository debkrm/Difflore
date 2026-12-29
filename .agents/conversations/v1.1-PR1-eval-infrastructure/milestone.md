# PR 1 — Evaluation Infrastructure (`EVAL_METRICS_NOTES.md` v1.1 Plan)

## Goal
Establish clean, reproducible, experiment-fingerprinted evaluation infrastructure with explicit `EmbeddingAdapter` injection, first-class query/document embedding methods, and per-query rank + separated latency diagnostics.

## Work Items
1. **Explicit `EmbeddingAdapter` Injection**
   - `run_m10_retrieval_comparison()` and `run_m10_benchmark_suite()` in `src/difflore/eval/benchmark.py` accept an injected `embedder: EmbeddingAdapter` without loading `.env` directly.
   - Offline CI tests/entrypoints explicitly pass `HashEmbeddingAdapter`.
   - A configurable evaluation runner calls `create_embedding_adapter()` and injects the resulting adapter.
2. **Explicit Query/Document Interface**
   - Add `embed_documents(texts)` alongside `embed_query(text)` on `EmbeddingAdapter` (`src/difflore/rag/embeddings.py`), keeping `embed_texts` as a backward-compatible alias.
   - Support query/document instructions and prefixes (e.g., BGE query instruction, Nomic `search_query:` / `search_document:`) as first-class parameters, including proper role-separated caching in `CachedEmbeddingAdapter`.
3. **Full Experiment-Fingerprinted Qdrant Collections**
   - Hash canonical experiment configuration (`model_name`, `revision`, `dimension`, `prefix_config`, `corpus_snapshot`, `chunking_config`, `parser_version`, `normalization`, `distance_metric`) as the Qdrant collection ID.
   - Store the full configuration as metadata and guard against mixing incompatible vector spaces or configurations.
4. **Diagnostic & Latency Instrumentation**
   - Log and return per-query `bm25_rank`, `vector_rank`, `rrf_rank`, `candidate_recall@16`, and `final_recall@8`.
   - Separate **Retrieval**, **Reranking**, and **End-to-End** latency (`mean`, `p50`, `p95`, hardware, warm-up, candidate count).

## Verification Commands
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/pytest -q`
