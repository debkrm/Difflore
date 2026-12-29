# PR 2 — Retrieval Diagnostics & `BAAI/bge-small-en-v1.5` Experiment (`EVAL_METRICS_NOTES.md` v1.1 Plan)

## Goal
Implement weighted dense+BM25 fusion, BM25-candidate dense rescoring, and a development-vs-frozen-test experiment harness comparing raw vs BGE-instructed queries across exact-identifier and natural-language architecture queries with bootstrap confidence intervals.

## Work Items
1. **Strict Development vs Frozen Test Separation**
   - Tune and select retrieval/fusion configurations strictly on **development** cases (`evals/datasets/m11_retrieval_dev.json`), reserving `evals/datasets/m10_frozen_benchmark.json` strictly for final confirmation.
2. **BGE Query Instruction & Embeddings**
   - Expose canonical `BGE_QUERY_INSTRUCTION` (`"Represent this sentence for searching relevant passages: "`) in `src/difflore/rag/embeddings.py` so raw queries vs BGE-instructed queries can be compared cleanly via `SentenceTransformersEmbeddingAdapter` (`BAAI/bge-small-en-v1.5`, 384d normalized) or an injected `EmbeddingAdapter`.
3. **5-Configuration Retrieval & Fusion Comparison**
   - Support and compare all 5 configurations in `src/difflore/rag/qdrant_store.py` & `src/difflore/eval/retrieval_experiment.py`:
     1. `bm25_only` (baseline)
     2. `vector_only` (dense vector only)
     3. `hybrid_rrf` (dense + BM25 RRF)
     4. `hybrid_weighted` (weighted fusion of normalized dense + BM25 scores)
     5. `bm25_candidates_vector_rescore` (BM25 candidate retrieval + dense vector-score rescoring)
4. **Category Breakdown & Bootstrap Confidence Intervals**
   - Report metrics across **exact-identifier** vs **natural-language architecture** queries (and overall), including per-category counts, `Recall@k`, `MRR`, `Exact Symbol Hit Rate`, `candidate_recall@16`, and bootstrap 95% confidence intervals.
5. **Configurable Experiment Runner & Unit Tests**
   - Provide `scripts/run_bge_retrieval_experiment.py` (with `--offline` for CI/offline verification and live `BAAI/bge-small-en-v1.5` execution) and comprehensive unit tests.

## Verification Commands
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline`
