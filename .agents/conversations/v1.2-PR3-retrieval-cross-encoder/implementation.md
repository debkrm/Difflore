## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.2-PR3-retrieval-cross-encoder
- **Scope / Findings Addressed:** Initial v1.2 PR 3 implementation (`v1.2_roadmap.md` §3 — Expanded Frozen Retrieval Benchmark & Cross-Encoder Reranking)

### Completed Work
- `.agents/conversations/v1.2-PR3-retrieval-cross-encoder/milestone.md`: Created PR 3 milestone contract from `v1.2_roadmap.md` §3.
- `evals/datasets/m12_retrieval_frozen.json`: Created expanded 30-case frozen retrieval benchmark (`split="frozen_test"`, `version="1.2.0"`) with 6 cases per category across `architecture`, `exact_symbol_lookup`, `error_message_lookup`, `cross_file_data_flow`, and `documentation`, strictly disjoint from `evals/datasets/m11_retrieval_dev.json` (zero query, expected-file, and expected-symbol overlap) while leaving `evals/datasets/m10_frozen_benchmark.json` unchanged.
- `evals/README.md`: Documented `m11_retrieval_dev.json`, `m12_retrieval_frozen.json`, and `m11_benchmark_90.json`.
- `scripts/run_bge_retrieval_experiment.py` & `scripts/run_cross_encoder_rerank_experiment.py`: Updated default `--frozen-dataset` to `evals/datasets/m12_retrieval_frozen.json` and added `ArgumentDefaultsHelpFormatter` + `--frozen-dataset` help text.
- `tests/unit/test_v12_pr3_retrieval_frozen.py`: Added unit tests verifying `m12_retrieval_frozen.json` schema/counts/indexed files and symbols, strict disjointness from `m11_retrieval_dev.json`, backward compatibility of `m10_frozen_benchmark.json`, 5-category `run_pr3_rerank_experiment` reporting, and updated runner `--frozen-dataset` defaults.
- `artifacts/evals/v12_pr3_bge_retrieval.json`: Executed live `BAAI/bge-small-en-v1.5` (rev `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`) + BM25 retrieval evaluation against `m11_retrieval_dev.json` (20 cases) and `m12_retrieval_frozen.json` (30 cases).
- `artifacts/evals/v12_pr3_cross_encoder_rerank.json`: Executed live `cross-encoder/ms-marco-MiniLM-L6-v2` (rev `233902d25c440f23af6f7d6e94d2946bac0bee0a`) + `BAAI/bge-small-en-v1.5` + BM25 RRF evaluation across candidate pools `16`, `32`, `50` under the PR 3 acceptance gate (`latency_budget_ms=250.0`).
- `docs/v12-pr3-retrieval-cross-encoder-eval.md`: Documented live BGE + BM25 RRF and Cross-Encoder metrics, per-category frozen breakdowns, confidence intervals, and the strict acceptance-gate decision (`hybrid` + `SimpleLexicalReranker` retained as default; `CrossEncoderReranker` kept opt-in due to `1242.274 ms` dev p95 > `250.0 ms` CPU latency budget, `adopted=False`).

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `141 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `167 passed, 1 skipped, 3 warnings in 59.37s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline > /dev/null` -> exit 0
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline > /dev/null` -> exit 0
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --revision 5c38ec7c405ec4b44b94cc5a9bb96e735b38267a > artifacts/evals/v12_pr3_bge_retrieval.json` (outside sandbox for HF Hub weight download) -> exit 0 (`dev_selected`: `raw_query` `hybrid_rrf` Recall@8 `0.8917`, MRR `0.8083`, p95 `35.741 ms`; frozen 30 cases: `bm25_only` Recall@8 `0.6833` / MRR `0.5389` vs `hybrid_rrf` Recall@8 `0.7722` / MRR `0.7387`, p95 `41.150 ms`)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --embedder-revision 5c38ec7c405ec4b44b94cc5a9bb96e735b38267a --reranker-revision 233902d25c440f23af6f7d6e94d2946bac0bee0a > artifacts/evals/v12_pr3_cross_encoder_rerank.json` (outside sandbox for HF Hub weight download) -> exit 0 (`selected_dev_reranked`: `hybrid_rrf_top_16`, `improves_dev_quality=True`, `frozen_confirmed=True` [frozen Recall@8 `0.7556 -> 0.8722`, MRR `0.7206 -> 0.8750`], `within_latency_budget=False` [`dev_e2e_p95_ms=1242.274 > 250.0`], `dev_gate_passed=False`, `adopted=False`)
- Secret scan across new/modified PR 3 files and artifacts -> `NO_SECRETS_FOUND`; `git diff .env.example` -> empty.

### Assumptions & Tradeoffs
- Per the strict PR 3 adoption gate (`v1.2_roadmap.md` §3), `CrossEncoderReranker` was not promoted to the production default because CPU reranking p95 latency (`1242.274 ms` dev, `1364.137 ms` frozen) exceeds the `250.0 ms` latency budget (`adopted=False`), even though it improves retrieval quality on both `dev` and `frozen_test`.
- `RetrievalService.search(..., mode="hybrid")` and `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` remain the validated hybrid target, while `EMBEDDING_PROVIDER=hash` remains the zero-dependency default in `src/difflore/core/config.py` so CI/offline tests run without `[ml]` or model downloads.
- Hosted LLM evaluations were not re-run because default retrieval/reranker settings did not change; PR 1 hosted baselines (`gemini-3.5-flash-lite`, `qwen/qwen4-35b-a3b`) remain applicable, and live Ollama benchmarks remain excluded per `v1.2_roadmap.md` §3–4.
- Changes currently sit on branch `feat/v1.2-pr2-live-grounding-upgrades` (alongside the pre-existing untracked `gnome-ext-hanabi/` directory); stage/commit PR 3 files on a dedicated PR 3 branch outside the sandbox while excluding `gnome-ext-hanabi/`.

### Known Issues / Notes for Reviewer
- None.


## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.2-PR3-retrieval-cross-encoder
- **Scope / Findings Addressed:** Addresses Review Round 1 Finding 1 (and documents Finding 2 git-tree state)

### Completed Work
- `tests/unit/test_v12_pr3_retrieval_frozen.py`:
  - **Finding 1:** Updated `test_pr3_rerank_experiment_reports_five_frozen_categories()` to assert all `acceptance_gate` fields (`improves_dev_quality`, `within_latency_budget`, `dev_gate_passed`, `frozen_confirmed`, `adopted`) on the standard `500.0 ms` offline run (`adopted=True`) and added a tight-latency-budget (`0.0001 ms`) check against `evals/datasets/m12_retrieval_frozen.json` verifying `improves_dev_quality=True` and `frozen_confirmed=True` while `within_latency_budget=False`, `dev_gate_passed=False`, and `adopted=False`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `141 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `167 passed, 1 skipped, 3 warnings in 60.57s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline > /dev/null` -> exit 0
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline > /dev/null` -> exit 0

### Assumptions & Tradeoffs
- **Finding 2:** `.git/refs/heads/` is read-only inside the command sandbox, so PR 3 changes remain uncommitted on branch `feat/v1.2-pr2-live-grounding-upgrades`; when staging and committing on a dedicated PR 3 branch outside the sandbox, exclude the unrelated untracked `gnome-ext-hanabi/` directory.

### Known Issues / Notes for Reviewer
- None.
