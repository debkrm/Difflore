# PR 3 — Cross-Encoder Reranking (`EVAL_METRICS_NOTES.md` v1.1 Plan)

## Goal
Implement a production-compatible `CrossEncoderReranker` (`cross-encoder/ms-marco-MiniLM-L6-v2` with explicit sequence-length/truncation policy and immutable revision forwarding) and evaluate reranking across `BM25` and `hybrid` candidate pools (`top-16`, `top-32`, `top-50`) under a strict development + frozen-test acceptance gate.

## Work Items
1. **Cross-Encoder Reranker (`src/difflore/rag/retrieval.py`)**
   - Add a `Reranker` protocol shared by `SimpleLexicalReranker` and `CrossEncoderReranker`.
   - Implement `CrossEncoderReranker` supporting `model_name="cross-encoder/ms-marco-MiniLM-L6-v2"`, immutable `revision` forwarding, `max_length`, and explicit chunk truncation metadata (`truncation_policy`, `max_input_chars`).
2. **Multi-Pool Reranking Experiment Harness (`src/difflore/eval/rerank_experiment.py`)**
   - Evaluate `bm25_only` and `hybrid_rrf` candidates across candidate pool sizes `top-16`, `top-32`, and `top-50`.
   - Record separated **Retrieval**, **Reranking**, and **End-to-End** latency (`mean_ms`, `p50_ms`, `p95_ms`), per-category (`exact_identifier`, `natural_language_architecture`) metrics, `candidate_recall@K`, `Recall@8`, `MRR`, `Exact Symbol Hit Rate`, bootstrap 95% CIs, and sequence truncation metadata.
3. **Acceptance Gate (Dev + Latency Budget + Frozen Confirmation)**
   - Tune/select candidate source and pool size strictly on **development** cases (`evals/datasets/m11_retrieval_dev.json`).
   - Adopt a reranker only when it strictly improves retrieval quality on **development**, stays within the end-to-end latency budget, and confirms improvement on **frozen test** cases (`evals/datasets/m10_frozen_benchmark.json`).
4. **Configurable Runner & Unit Tests**
   - Provide `scripts/run_cross_encoder_rerank_experiment.py` (with `--offline` for CI and live mode requiring immutable `--embedder-revision` and `--reranker-revision`) and comprehensive unit tests.

## Verification Commands
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline`
