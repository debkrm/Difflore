# v1.2 PR 3 — Expanded Frozen Retrieval Benchmark & Cross-Encoder Reranking (`v1.2_roadmap.md` §3)

## Goal
Resolve the PR 2/PR 3 retrieval adoption deadlock with an expanded multi-category frozen retrieval benchmark and live cross-encoder reranking evaluation.

## Work Items
1. **Expanded Frozen Retrieval Benchmark (`evals/datasets/m12_retrieval_frozen.json`)**
   - Expand beyond the 2 architecture cases in `m10_frozen_benchmark.json` into a statistically meaningful multi-category frozen retrieval set covering `architecture`, `exact_symbol_lookup`, `error_message_lookup`, `cross_file_data_flow`, and `documentation`.
   - Keep `evals/datasets/m10_frozen_benchmark.json` untouched for backward compatibility.
   - Ensure strict disjointness from `evals/datasets/m11_retrieval_dev.json` (zero query, expected-file, and expected-symbol overlap).
2. **Live Cross-Encoder + BGE + BM25 RRF Evaluation**
   - Run live `BAAI/bge-small-en-v1.5` (raw vs instructed) + BM25 RRF evaluation against `m11_retrieval_dev.json` and the expanded `m12_retrieval_frozen.json`.
   - Run live `cross-encoder/ms-marco-MiniLM-L6-v2` + `BAAI/bge-small-en-v1.5` + BM25 RRF evaluation across candidate pools (`16`, `32`, `50`) under the PR 3 adoption gate (`dev` + latency budget + expanded `frozen_test`).
   - Record immutable model revisions, separated retrieval/reranking/end-to-end latency, per-category breakdown, and bootstrap 95% CIs.
   - Live local `Ollama` full-benchmark testing remains excluded due to hardware speed constraints (`v1.2_roadmap.md` §3–4).
3. **Strict Adoption Gate & Configuration Alignment**
   - Adopt hybrid/reranking defaults only if `dev` + latency budget + expanded `frozen_test` all pass; otherwise preserve existing defaults or adopt only the gate-passing components while keeping zero-dependency CI (`hash`) and safety boundaries intact.
4. **Tests & Evaluation Documentation**
   - Update runner defaults (`scripts/run_cross_encoder_rerank_experiment.py`, `scripts/run_bge_retrieval_experiment.py`) and `evals/README.md`.
   - Add unit tests verifying expanded frozen dataset integrity, disjointness from `dev`, and PR 3 adoption-gate behavior.
   - Document measured findings and adoption decision in `docs/v12-pr3-retrieval-cross-encoder-eval.md`.

## Verification Commands
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/pytest -q`
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline`
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline`
