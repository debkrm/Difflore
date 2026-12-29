## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR3-cross-encoder-reranking
- **Scope / Findings Addressed:** Initial PR 3 implementation (`EVAL_METRICS_NOTES.md` §3 PR 3 — Cross-Encoder Reranking & Acceptance Gate)

### Completed Work
- `src/difflore/rag/retrieval.py`: Added `Reranker` protocol (`SimpleLexicalReranker` and `CrossEncoderReranker` conform; `RetrievalService` accepts `Reranker | None`). Implemented `CrossEncoderReranker` (`cross-encoder/ms-marco-MiniLM-L6-v2`) with immutable `revision` forwarding to `sentence_transformers.CrossEncoder`, explicit `max_length` (default `512`), `max_input_chars` (default `2000`), and `truncation_policy` (`head_chars_with_header` / `head_chars_only`), plus `config_metadata()` and `ServiceUnavailableError` handling when `sentence-transformers` is missing.
- `src/difflore/eval/rerank_experiment.py`: Implemented `run_pr3_rerank_experiment(...)` evaluating `bm25_only` and `hybrid_rrf` candidate pools across `top-16`, `top-32`, and `top-50` on dev (`evals/datasets/m11_retrieval_dev.json`), recording separated `retrieval`, `reranking`, and `end_to_end` latencies (`mean_ms`, `p50_ms`, `p95_ms`), per-category (`exact_identifier`, `natural_language_architecture`) metrics, `candidate_recall_at_k`, `Recall@8`, `MRR`, `Exact Symbol Hit Rate`, bootstrap 95% CIs, and reranker truncation metadata, followed by frozen-test confirmation (`evals/datasets/m10_frozen_benchmark.json`) and a strict `adopted = dev_gate_passed and frozen_confirmed` acceptance gate.
- `scripts/run_cross_encoder_rerank_experiment.py`: Added configurable runner supporting `--offline` (`HashEmbeddingAdapter(64)` + `SimpleLexicalReranker`) and live mode enforcing explicit immutable `--embedder-revision` and `--reranker-revision` flags.
- `tests/unit/test_m11_rerank_experiment.py`: Added unit tests covering `CrossEncoderReranker` revision forwarding, truncation policy, validation errors, missing-package handling, live-runner revision guards, multi-pool evaluation (`16`, `32`, `50`), and acceptance-gate latency budget enforcement.
- `.agents/conversations/v1.1-PR3-cross-encoder-reranking/milestone.md`: Created PR 3 handoff contract.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts/run_cross_encoder_rerank_experiment.py` -> `129 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts/run_cross_encoder_rerank_experiment.py` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `141 passed, 1 skipped, 3 warnings in 38.56s` (exit 0)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> exit 0 (baselines `bm25_only`/`hybrid_rrf` + 6 pool configs `top_16`/`top_32`/`top_50`, separated retrieval/reranking/e2e latencies, acceptance gate, and frozen confirmation)

### Assumptions & Tradeoffs
- Live `cross-encoder/ms-marco-MiniLM-L6-v2` weights (Hugging Face commit `233902d25c440f23af6f7d6e94d2946bac0bee0a`, `86.66 MiB` `model.safetensors`) have not been downloaded or executed yet; CI/unit tests verify `CrossEncoderReranker` with a mocked `CrossEncoder` and run offline smoke evaluation via `--offline`.

### Known Issues / Notes for Reviewer
- Live `BAAI/bge-small-en-v1.5` + `cross-encoder/ms-marco-MiniLM-L6-v2` execution is pending explicit user approval after code review.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-29
- **Milestone:** v1.1-PR3-cross-encoder-reranking
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, and 4

### Completed Work
- `src/difflore/rag/retrieval.py` (Finding 1): Added `_reranker_cache_identity()` on `RetrievalService` and included `"reranker": self._reranker_cache_identity() if rerank else None` in `_retrieval_cache_key()` so switching rerankers or reranker configs (`revision`, `truncation_policy`, `max_length`) never collides in Redis cache.
- `scripts/run_cross_encoder_rerank_experiment.py` (Finding 3): Updated `main()` to catch `(ValueError, ValidationError)` so invalid CLI flags (`--max-length`, `--max-input-chars`, `--truncation-policy`) emit a clean `parser.error` instead of a traceback.
- `tests/unit/test_m11_rerank_experiment.py` (Findings 1, 2, 3): Added assertions for `head_chars_only` truncation policy, `dev_gate_passed=True` + `frozen_confirmed=False -> adopted=False`, `test_retrieval_service_cache_key_isolates_rerankers`, and `test_cli_runner_handles_cross_encoder_validation_error_cleanly`.
- `.agents/conversations/v1.1-PR3-cross-encoder-reranking/implementation.md` (Finding 4): Re-verified exact file counts (`132 files already formatted` for `src tests scripts`) and recorded updated Round 2 outcomes.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `132 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `143 passed, 1 skipped, 3 warnings in 38.04s` (exit 0)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline >/dev/null` -> exit 0

### Assumptions & Tradeoffs
- None.

### Known Issues / Notes for Reviewer
- Live `BAAI/bge-small-en-v1.5` + `cross-encoder/ms-marco-MiniLM-L6-v2` execution remains ready to run once approved.
