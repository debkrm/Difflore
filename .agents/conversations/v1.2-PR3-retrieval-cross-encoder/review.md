## Review Round 1

Status: APPROVED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Expanded Frozen Retrieval Benchmark (`evals/datasets/m12_retrieval_frozen.json`): PASS — 30 cases (`version="1.2.0"`, `split="frozen_test"`) with 6 cases each across `architecture`, `exact_symbol_lookup`, `error_message_lookup`, `cross_file_data_flow`, and `documentation`; zero query, expected-file, and expected-symbol overlap with `evals/datasets/m11_retrieval_dev.json`; all 30 expected files exist and all expected symbols resolve in indexed chunks; all six `error_message_lookup` queries occur in their expected files/chunks; `evals/datasets/m10_frozen_benchmark.json` unchanged vs HEAD (`git diff --exit-code` clean, 2 architecture cases retained).
- Work Item 2 — Live Cross-Encoder + BGE + BM25 RRF Evaluation: PASS — live artifacts present at `artifacts/evals/v12_pr3_bge_retrieval.json` and `artifacts/evals/v12_pr3_cross_encoder_rerank.json` (gitignored local artifacts, consistent with prior PR reports). Immutable revisions recorded (`BAAI/bge-small-en-v1.5` `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` in collection metadata; `cross-encoder/ms-marco-MiniLM-L6-v2` `233902d25c440f23af6f7d6e94d2946bac0bee0a` in reranker metadata), separated retrieval/reranking/end-to-end latency, per-category breakdowns, bootstrap 95% CIs, and candidate pools `16`/`32`/`50` present. Live Ollama remains excluded as required. Reviewer did not re-run live HF inference; offline runners and artifact/report consistency were verified.
- Work Item 3 — Strict Adoption Gate & Configuration Alignment: PASS — `acceptance_gate.adopted=False` because `within_latency_budget=False` (`dev_e2e_p95_ms=1242.274 > 250.0`) and `dev_gate_passed=False`, while `improves_dev_quality=True` and `frozen_confirmed=True`. No source/config changes (`git diff` touches only `evals/README.md` and the two scripts), so existing defaults remain: `RetrievalService` defaults to `mode="hybrid"` / `rerank=True` with `SimpleLexicalReranker` (`src/difflore/rag/retrieval.py:338,449-451`), and `embedding_provider="hash"` / `embedding_model="BAAI/bge-small-en-v1.5"` (`src/difflore/core/config.py:63-64`) preserves zero-dependency CI. Safety boundaries unchanged.
- Work Item 4 — Tests & Evaluation Documentation: PASS — runner defaults updated to `evals/datasets/m12_retrieval_frozen.json` (`scripts/run_bge_retrieval_experiment.py:70`, `scripts/run_cross_encoder_rerank_experiment.py:89`), `evals/README.md:16-18` documents `m11_retrieval_dev.json`, `m12_retrieval_frozen.json`, and `m11_benchmark_90.json` (47 dev / 43 frozen_test verified), `tests/unit/test_v12_pr3_retrieval_frozen.py:21-123` verifies dataset integrity, disjointness, m12 reporting, and runner defaults, and `docs/v12-pr3-retrieval-cross-encoder-eval.md` documents all measured findings and the strict adoption decision. Every numeric value in the report matches the artifacts (metric, CI, latency, per-category, and gate checks passed with no mismatches). Adoption-gate assertions on the expanded frozen set are missing in the new test file (Minor Finding 1).
- Stack / free-build / scope / safety guardrails: PASS — no new dependencies, no paid SaaS requirement, no `.env.example` change, no secrets in new/modified files or artifacts, no mutating-tool or deferred-milestone scope introduced.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `141 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `167 passed, 1 skipped, 3 warnings in 50.55s` (exit 0)
- `.venv/bin/python scripts/run_bge_retrieval_experiment.py --offline` -> exit 0; report used `frozen_dataset=evals/datasets/m12_retrieval_frozen.json`, `cases=30`, and all 5 frozen categories
- `.venv/bin/python scripts/run_cross_encoder_rerank_experiment.py --offline` -> exit 0; report used `frozen_dataset=evals/datasets/m12_retrieval_frozen.json`, `cases=30`, all 5 frozen categories, and `acceptance_gate` fields present
- Independent dataset audit (`.venv/bin/python` inline script, no project files written) -> m12 cases `30`, counts `6/6/6/6/6`, unique IDs, zero query/file/symbol overlap with `m11_retrieval_dev.json`, all expected files exist, all expected symbols present in indexed chunks, no symbol ambiguity, all six error-message queries present in expected chunks; only `m11_benchmark_90.json` query matches are `FRZ-ARCH-001`/`FRZ-ARCH-002` ↔ `ARCH-T01`/`ARCH-T02` (both `frozen_test`, not dev)
- Report-vs-artifact audit (Python script comparing every documented metric, CI, latency, per-category value, and gate boolean against both artifact JSONs) -> no mismatches
- `git diff --exit-code -- evals/datasets/m10_frozen_benchmark.json` -> `m10 unchanged vs HEAD`
- `git status --short` -> `M evals/README.md`, `M scripts/run_bge_retrieval_experiment.py`, `M scripts/run_cross_encoder_rerank_experiment.py`; untracked PR 3 folder, `docs/v12-pr3-retrieval-cross-encoder-eval.md`, `evals/datasets/m12_retrieval_frozen.json`, `tests/unit/test_v12_pr3_retrieval_frozen.py`, plus unrelated `gnome-ext-hanabi/`; branch `feat/v1.2-pr2-live-grounding-upgrades`
- Secret regex scan across new/modified PR 3 files and both artifacts -> `NO_SECRETS_FOUND`; `git diff -- .env.example` -> empty
- Live Hugging Face model re-runs were not executed by the reviewer; live results were checked from the existing artifacts and report

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: tests/unit/test_v12_pr3_retrieval_frozen.py:84-109

The new test runs `run_pr3_rerank_experiment` against the expanded `m12_retrieval_frozen.json` and asserts the frozen case count and the 5 category breakdowns, but it never asserts any `acceptance_gate` field (`improves_dev_quality`, `within_latency_budget`, `dev_gate_passed`, `frozen_confirmed`, `adopted`). The existing adoption-gate assertions in `tests/unit/test_m11_rerank_experiment.py:159-208` still use the old 2-case `m10_frozen_benchmark.json`, so a regression in gate behavior specific to the 5-category expanded frozen split would not be caught by the new PR 3 tests.

Expected:
- Add assertions on the PR 3 acceptance-gate behavior while using `m12_retrieval_frozen.json` (for example, assert consistency of `dev_gate_passed`/`within_latency_budget`/`frozen_confirmed`/`adopted` for the offline run, and a tight-latency-budget case that forces `adopted=False`).

Evidence:
- `tests/unit/test_v12_pr3_retrieval_frozen.py:84-109` only checks `frozen["cases"] == 30` and `by_category` counts; the report returned by the offline run contains `acceptance_gate` with `adopted=True`, `dev_gate_passed=True`, `within_latency_budget=True`, `frozen_confirmed=True`, but no test asserts these.
- `tests/unit/test_m11_rerank_experiment.py:159-208` asserts gate fields only with `frozen_dataset_path=Path("evals/datasets/m10_frozen_benchmark.json")`.

## Finding 2

Severity: Nit
Status: Open
Location: (working tree)

All PR 3 changes are uncommitted in the working tree on branch `feat/v1.2-pr2-live-grounding-upgrades`; the new PR 3 files are untracked and unrelated `gnome-ext-hanabi/` is present. This is disclosed in Implementation Round 1.

Expected:
- Before this PR is committed/merged, stage and commit the PR 3 files on a dedicated branch and exclude `gnome-ext-hanabi/`.

Evidence:
- `git status --short`: three modified tracked files plus untracked `.agents/conversations/v1.2-PR3-retrieval-cross-encoder/`, `docs/v12-pr3-retrieval-cross-encoder-eval.md`, `evals/datasets/m12_retrieval_frozen.json`, `tests/unit/test_v12_pr3_retrieval_frozen.py`, and `gnome-ext-hanabi/`; `git branch --show-current` -> `feat/v1.2-pr2-live-grounding-upgrades`; disclosed at `.agents/conversations/v1.2-PR3-retrieval-cross-encoder/implementation.md:32`.

## Review Round 2

Status: APPROVED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Expanded Frozen Retrieval Benchmark (`evals/datasets/m12_retrieval_frozen.json`): PASS — dataset unchanged since Round 1 (30 cases, 6 per category, strict disjointness from `m11_retrieval_dev.json`, `m10_frozen_benchmark.json` unchanged vs HEAD).
- Work Item 2 — Live Cross-Encoder + BGE + BM25 RRF Evaluation: PASS — live artifacts and `docs/v12-pr3-retrieval-cross-encoder-eval.md` unchanged since Round 1; Round 1 audit confirmed pinned revisions, separated latencies, per-category breakdowns, bootstrap 95% CIs, and report-vs-artifact consistency.
- Work Item 3 — Strict Adoption Gate & Configuration Alignment: PASS — live artifact gate still records `adopted=False` due to `within_latency_budget=False`; no production config/default changes. New tests now assert the gate fields on the expanded frozen set, including a tight-budget case that forces `adopted=False`.
- Work Item 4 — Tests & Evaluation Documentation: PASS — Finding 1 addressed in `tests/unit/test_v12_pr3_retrieval_frozen.py:111-135`; runner defaults (`scripts/run_bge_retrieval_experiment.py:70`, `scripts/run_cross_encoder_rerank_experiment.py:89`), `evals/README.md:16-18`, and the evaluation report remain as verified in Round 1.
- Stack / free-build / scope / safety guardrails: PASS — no new files or dependencies beyond Round 1; no secrets; no `.env.example` change.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `141 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `167 passed, 1 skipped, 3 warnings in 53.51s` (exit 0)
- `nl -ba tests/unit/test_v12_pr3_retrieval_frozen.py | sed -n '84,160p'` -> standard offline run asserts `adopted=True` with all gate fields true (`lines 111-116`); tight `latency_budget_ms=0.0001` run on `m12_retrieval_frozen.json` asserts `improves_dev_quality=True`, `within_latency_budget=False`, `dev_gate_passed=False`, `frozen_confirmed=True`, `adopted=False` (`lines 118-135`)
- `git status --short` / `git branch --show-current` -> same uncommitted working tree state on `feat/v1.2-pr2-live-grounding-upgrades`; only `tests/unit/test_v12_pr3_retrieval_frozen.py` changed since Round 1 (`mtime` 20:25)
- `git diff --exit-code -- evals/datasets/m10_frozen_benchmark.json` -> `m10 unchanged vs HEAD`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `tests/unit/test_v12_pr3_retrieval_frozen.py:111-116` asserts all `acceptance_gate` fields (`improves_dev_quality`, `within_latency_budget`, `dev_gate_passed`, `frozen_confirmed`, `adopted`) on the standard `500.0 ms` run against `m12_retrieval_frozen.json`; `tests/unit/test_v12_pr3_retrieval_frozen.py:118-135` asserts the tight-budget path forces `dev_gate_passed=False` and `adopted=False` while `frozen_confirmed=True`.
- Finding 2 (from Round 1): Open — working tree remains uncommitted on `feat/v1.2-pr2-live-grounding-upgrades` with untracked PR 3 files and unrelated `gnome-ext-hanabi/`; Implementation Round 2 notes `.git/refs/heads/` is read-only in the command sandbox. Nit only, not blocking.

### Findings

## Finding 2 (carried from Round 1)

Severity: Nit
Status: Open
Location: (working tree)

PR 3 changes remain uncommitted on branch `feat/v1.2-pr2-live-grounding-upgrades`; new PR 3 files are untracked and unrelated `gnome-ext-hanabi/` is present. This is disclosed in Implementation Round 2.

Expected:
- Commit PR 3 on a dedicated branch, include all PR 3 files, and exclude `gnome-ext-hanabi/`.

Evidence:
- `git status --short` and `git branch --show-current` output above; `.agents/conversations/v1.2-PR3-retrieval-cross-encoder/implementation.md` Round 2 notes `.git/refs/heads/` is read-only in the command sandbox.
