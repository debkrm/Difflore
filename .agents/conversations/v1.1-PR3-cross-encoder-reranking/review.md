## Review Round 1

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — `Reranker` protocol shared by `SimpleLexicalReranker` and `CrossEncoderReranker`, immutable `revision` forwarding, `max_length`, `max_input_chars`, `truncation_policy`, `config_metadata()`: PASS — `src/difflore/rag/retrieval.py:68-221`; `RetrievalService.__init__` accepts `Reranker | None` (`retrieval.py:306`).
- Work Item 2 — Multi-pool reranking harness (`bm25_only`, `hybrid_rrf` x `top-16/32/50`), separated retrieval/reranking/end-to-end latency (`mean_ms`, `p50_ms`, `p95_ms`), per-category metrics (`exact_identifier`, `natural_language_architecture`), `candidate_recall_at_k`, `recall_at_k` (top-8), `mrr`, `exact_symbol_hit_rate`, bootstrap 95% CIs, truncation metadata: PASS — `src/difflore/eval/rerank_experiment.py:26-140`, `185-326`; verified in offline report (`dev_results.reranked` has all 6 keys, each with `by_category` containing both categories).
- Work Item 3 — Strict dev-only selection, latency budget gate, frozen-test confirmation, `adopted = dev_gate_passed and frozen_confirmed`: PASS — `rerank_experiment.py:213-268, 300-315`. Offline run: dev gate passed (`improves_dev_quality=True`, `within_latency_budget=True`, `dev_e2e_p95_ms=49.332 <= 250.0`), frozen confirmation failed (`bm25_only` frozen recall 1.0/mrr 0.6 vs reranked `hybrid_rrf_top_50` recall 0.25/mrr 0.25), so `adopted=False`, as the strict gate requires. I also verified independently that dev quality improvement is a real reranker effect and not a candidate-pool artifact: unreranked top-8 equals first 8 of the pool-50 list for both sources (`hybrid_rrf` top-8 recall/mrr `0.5167/0.2713` vs pool-50 reranked top-8 `0.8917/0.7875`).
- Work Item 4 — Configurable runner with `--offline` and live-mode immutable revision guards plus unit tests: PASS — `scripts/run_cross_encoder_rerank_experiment.py:23-79, 109-123`; `tests/unit/test_m11_rerank_experiment.py` (4 tests).
- Stack / free-build / scope guardrails: PASS — offline path uses `HashEmbeddingAdapter(64)` + `SimpleLexicalReranker`; live path uses local Sentence Transformers adapters; no paid SaaS, no secrets, no premature M11+ scope beyond the PR 3 contract.
- Safety / security: PASS — model weights are pinned via explicit revision in live mode; repository chunk content is treated as data only (passed to reranker as text); no mutating tools added.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `132 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `141 passed, 1 skipped, 3 warnings in 32.50s` (exit 0); skip is pre-existing (`tests/integration/test_live_services_rq.py` / `tests/unit/test_mutating_tools_and_approval.py`)
- `.venv/bin/pytest -q -rs tests/unit/test_m11_rerank_experiment.py` -> `4 passed, 1 warning in 7.55s` (exit 0)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> exit 0; report includes `selection_policy=strictly_dev_only`, baselines `bm25_only`/`hybrid_rrf`, 6 reranked configs (`top_16/32/50` per source), `acceptance_gate` with `adopted=False`, `frozen_confirmation.cases=2`, `environment.indexed_chunks=859`.
- `.venv/bin/python -c "import sentence_transformers..."` -> `sentence_transformers 4.1.0`; `CrossEncoder.__init__` accepts `max_length`, `revision`, `device` (source inspected: `max_length` sets `tokenizer_kwargs["model_max_length"]`, so sequence-length truncation is effective).
- Temporary read-only check script in `/tmp/pr3_review_check.py` (outside project tree) confirming reranker-only dev gain (numbers above). Project tree was not modified by this check.

### Prior Findings Status
None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/rag/retrieval.py:386-407

`RetrievalService._retrieval_cache_key` includes `rerank` (bool) and `embedder.model_name`, but not the reranker's identity or configuration. Now that `RetrievalService` accepts an injected `Reranker` (`retrieval.py:306`), switching between `SimpleLexicalReranker` and `CrossEncoderReranker` (or changing model/revision/truncation policy) returns cached results from the old reranker for up to `retrieval_cache_ttl_seconds` (default 300s). This is latent today because `CrossEncoderReranker` is not wired into production config paths, so it does not block PR 3.

Expected:
- Include the reranker's config metadata (for example `_reranker_metadata`/`config_metadata()`) in the retrieval cache key whenever `rerank=True`, so different rerankers never share cache entries.

Evidence:
- `payload = {"q": ..., "mode": ..., "top_k": ..., "rerank": rerank, "char_budget": ..., "filters": ..., "model": self.embedder.model_name, "gen": ...}` — no reranker fields.

## Finding 2

Severity: Minor
Status: Open
Location: tests/unit/test_m11_rerank_experiment.py:42-193

Two contract behaviors lack direct test assertions:
1. The `head_chars_only` truncation policy is never exercised (only `head_chars_with_header`); grep shows `head_chars_only` appears only in `retrieval.py:127` and in no test.
2. No test asserts that `frozen_confirmation.confirmed_improvement=False` alone forces `acceptance_gate.adopted=False` while the dev gate passes. The only test that sets `adopted=False` uses a tiny latency budget, which also fails the dev gate, so the frozen-gate block path is untested.

Expected:
- PR 3 Work Item 4 asks for comprehensive unit tests; the truncation policy options and the strict adoption gate (`adopted = dev_gate_passed and frozen_confirmed`) should each have a focused assertion.

Evidence:
- `grep -rn "head_chars_only" src tests scripts` -> only `src/difflore/rag/retrieval.py:127`.
- `test_pr3_rerank_experiment_pools_and_acceptance_gate` (`tests/unit/test_m11_rerank_experiment.py:142-193`) asserts `frozen_confirmation["cases"] == 2` but never asserts the `frozen_confirmed`/`adopted` relationship.

## Finding 3

Severity: Nit
Status: Open
Location: scripts/run_cross_encoder_rerank_experiment.py:109-123

`main()` catches only `ValueError` around `build_rerank_experiment_adapters`. `CrossEncoderReranker.__init__` raises `difflore.core.errors.ValidationError`, which does not subclass `ValueError` (`src/difflore/core/errors.py:49-52`). Live runs with an invalid `--max-length`, `--max-input-chars`, or `--truncation-policy` therefore print a traceback instead of a clean `parser.error`.

Expected:
- Catch `ValidationError` as well (or validate the flags before construction) so invalid CLI flags produce a clean argument error.

Evidence:
- `except ValueError as exc: parser.error(str(exc))` at line 122; constructor validation raises `ValidationError` at `retrieval.py:146-164`.

## Finding 4

Severity: Nit
Status: Open
Location: .agents/conversations/v1.1-PR3-cross-encoder-reranking/implementation.md:20

The verification line in `implementation.md` states `.venv/bin/ruff format --check src tests scripts/run_cross_encoder_rerank_experiment.py -> 129 files already formatted`, while the current tree reports `132 files already formatted` for the same command scope. The check still passes, so this is only an evidence-accuracy mismatch.

Expected:
- Re-run the verification commands against the final tree and update the recorded output in `implementation.md`.

Evidence:
- `.venv/bin/ruff format --check src tests scripts` -> `132 files already formatted` (exit 0).

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-29
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash)

### Milestone Gate Check
- Work Item 1 — `Reranker` protocol, `CrossEncoderReranker` with revision forwarding, `max_length`, truncation policy and metadata: PASS — unchanged from Round 1 and still present (`src/difflore/rag/retrieval.py:68-221`).
- Work Item 2 — Multi-pool reranking harness with separated latencies, per-category metrics, candidate recall, Recall@8, MRR, symbol hit rate, bootstrap CIs and truncation metadata: PASS — unchanged; offline report still contains baselines `bm25_only`/`hybrid_rrf` and all 6 reranked pool configs.
- Work Item 3 — Strict dev-only selection, latency budget gate, frozen confirmation, `adopted = dev_gate_passed and frozen_confirmed`: PASS — now directly asserted in tests (`dev_gate_passed=True`, `frozen_confirmed=False`, `adopted=False` in `tests/unit/test_m11_rerank_experiment.py:190-193`).
- Work Item 4 — Runner (`--offline`, live immutable revision guards, clean CLI validation) and unit tests: PASS — `scripts/run_cross_encoder_rerank_experiment.py:12, 122`; 6 unit tests in `tests/unit/test_m11_rerank_experiment.py`.
- Stack / free-build / scope / safety guardrails: PASS — no new dependencies, no secrets, no deferred-scope features. Cache-key fix only affects retrieval cache keying.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `132 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `143 passed, 1 skipped, 3 warnings in 33.13s` (exit 0)
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline >/dev/null` -> exit 0

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `RetrievalService._reranker_cache_identity()` (`src/difflore/rag/retrieval.py:386-390`) now feeds `"reranker"` in `_retrieval_cache_key` (`retrieval.py:407`); `test_retrieval_service_cache_key_isolates_rerankers` asserts distinct keys for `SimpleLexicalReranker` vs two `CrossEncoderReranker` configs and equal keys when `rerank=False`.
- Finding 2 (from Round 1): Resolved — `head_chars_only` is exercised (`tests/unit/test_m11_rerank_experiment.py:94-102`: returns `"a" * 80`, metadata policy `head_chars_only`); frozen-gate block path asserted (`tests/unit/test_m11_rerank_experiment.py:190-193`: `dev_gate_passed is True`, `frozen_confirmed is False`, `adopted is False`).
- Finding 3 (from Round 1): Resolved — `main()` catches `(ValueError, ValidationError)` (`scripts/run_cross_encoder_rerank_experiment.py:122`); `test_cli_runner_handles_cross_encoder_validation_error_cleanly` asserts `SystemExit` code 2 for `--max-length 4`.
- Finding 4 (from Round 1): Resolved — Implementation Round 2 records `.venv/bin/ruff format --check src tests scripts` -> `132 files already formatted`, matching my run.

### Findings

No open findings.
