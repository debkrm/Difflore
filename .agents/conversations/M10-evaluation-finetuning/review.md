## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) — `reviewer` skill

### Milestone Gate Check
- Work Item — Frozen representative dataset (6 categories): FAIL — dataset exists with all 6 categories, but 4 of 12 cases reference files that do not exist in their declared repository, and 10 of 12 cases have no evaluation harness.
- Work Item — Compare baseline against retrieval, prompt, and reranking improvements: FAIL — only `vector`/`lexical`/`hybrid` retrieval on 2 `architecture_question` cases is compared; no prompt or reranking comparison exists.
- Work Item — Decide whether fine-tuning is justified: PASS — documented in `docs/m10-evaluation-report.md` §4.
- Work Item — Safe training corpus with licensing and secret filtering: FAIL — secret filtering works, but manifest license provenance cannot be reproduced or verified from the repository.
- Work Item — Train/validation/test splits by repository: PASS — zero overlap in corpus manifest (`difflore-core` / `difflore-docs` / `sample-py-service`) and bug-log dataset (`repo-alpha..delta` / `repo-val-1..2` / `repo-holdout-a..b`).
- Work Item — Fine-tune small model for narrow objective: PASS — `FineTunedBugClassifier` (Multinomial Naive Bayes) for bug-type classification.
- Work Item — Evaluate quality, latency, cost, security, regression risk: PASS — numbers reproduce (see verification below); security probe passes; cost `$0.00`; latency lower; 0 regressions.
- Work Item — Keep baseline fallback and model versioning: PASS — `ModelRegistry` load + fallback verified; `routing_mode="baseline"` works without data migration.
- Deliverable — Final evaluation report: PASS — `docs/m10-evaluation-report.md` present and matches measured numbers (with retrieval/reranking scope gap noted above).
- Deliverable — Curated and filtered training dataset: PASS (dataset present and secret-filtered; license provenance tracked in Finding 3).
- Deliverable — Fine-tuned model experiment: PASS — `evals/models/bug_classifier_v1.1.0.json` matches registry SHA-256.
- Deliverable — Model registry/versioning notes: PASS — `docs/m10-model-registry.md`, `evals/models/registry.json`.
- Deliverable — Deployment recommendation: PASS — hybrid routing with baseline fallback documented.
- Exit Criterion — Meaningful improvement on held-out tasks: PASS — held-out accuracy `0.2500 -> 0.7500` (+0.5000), Macro F1 `0.1562 -> 0.6667` (+0.5105), 0 regressions (held-out `n=8`; small sample noted).
- Exit Criterion — No unacceptable security, licensing, latency, or cost problems: FAIL — security, latency, cost pass; licensing provenance fails (Finding 3).
- Exit Criterion — Roll back to baseline without data migration (from `MILESTONES.md`): PASS — verified via `ModelRegistry` baseline routing; however `milestone.md` omits this criterion (Finding 6).

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped, 3 warnings in 13.83s` (exit 0)
- `sha256sum evals/models/bug_classifier_v1.1.0.json` -> `5db06051e5a7d78e9d3a7d901c97e6be0061348105d3dcef0530af7e84db5dd9`, matches `evals/models/registry.json`
- Ad-hoc script in `/tmp` (no project files modified) running `train_bug_classifier_experiment` on `evals/datasets/m10_bug_logs_extended.json` -> `split_counts {'train': 24, 'val': 8, 'test': 8}`; test baseline `accuracy 0.25`, `macro_f1 0.1562`, finetuned `accuracy 0.75`, `macro_f1 0.6667`, `regressions []`, `improvements [test-02, test-05, test-06, test-07]`, `security_passed true`; val both `1.0` accuracy/`1.0` Macro F1
- Ad-hoc script running `run_m10_retrieval_comparison(Path("."), Path("evals/datasets/m10_frozen_benchmark.json"))` -> vector `recall 0.0 / mrr 0.0`; lexical `recall 1.0 / mrr 0.6 / symbol 1.0`; hybrid `recall 0.5 / mrr 0.25 / symbol 0.5` (matches report)
- Ad-hoc script running `run_m10_retrieval_comparison(Path("evals/fixtures/sample_py_service"), ...)` -> all three modes `recall 0.0 / mrr 0.0 / symbol 0.0`
- Ad-hoc script `detect_repo_license(Path("."))` -> `None`; `detect_repo_license(Path("evals/fixtures/sample_py_service"))` -> `None`
- Ad-hoc script `ModelRegistry.load(Path("evals/models/registry.json")).classify_with_fallback("Socket hang up waiting for upstream LLM gateway after 45000ms")` -> `served_by_version=v1.1.0-finetuned-bugclf`, `category=timeout_performance_issue`, `used_fallback=False`; with `routing_mode="baseline"` -> `served_by_version=v1.0.0-baseline`
- `find evals/fixtures/sample_py_service -type f` -> only `tests/test_routes.py`, `pyproject.toml`, `src/sample_py_service/api/routes.py`, `src/sample_py_service/api/schemas.py`, `README.md`; `ls src/pricing.py math_ops.py` -> both missing; fixture has no `src/difflore/core/cost.py`
- `find . -maxdepth 3 -iname "LICENSE*"` (excluding `.venv`) -> no results; `grep -n "license" pyproject.toml evals/fixtures/sample_py_service/pyproject.toml` -> no results
- `grep -c "ghp_\|sk-\|AKIA\|PRIVATE KEY\|BEGIN "` on `m10_training_corpus/*.jsonl` -> train 0, val 3 (benign matches: `difflore/<task-id>-...` text, `sk-* keys` prose), test 0; no real secret values found
- `wc -l evals/datasets/m10_training_corpus/*.jsonl` -> train 653, val 67, test 10 (matches manifest)

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: evals/datasets/m10_frozen_benchmark.json:8-33, 84-108

Four of the twelve frozen benchmark cases reference files that do not exist in the repository they declare (`evals/fixtures/sample_py_service`), so these frozen cases cannot be scored against the fixture:
- `M10-CC-001` (`line 14`, `file_path: src/difflore/core/cost.py`): fixture has only `src/sample_py_service/api/routes.py` and `src/sample_py_service/api/schemas.py`; `src/difflore/core/cost.py` exists only in the top-level Difflore repo.
- `M10-CC-002` (`line 27`, `file_path: src/pricing.py`): does not exist anywhere in the repo.
- `M10-PATCH-001` (`lines 89-93`, `math_ops.py`): does not exist in the fixture or main repo.
- `M10-PATCH-002` (`lines 103-107`, `math_ops.py`): does not exist in the fixture or main repo.

Expected:
- Every frozen benchmark case must reference real repository paths (or the fixture must contain the referenced files) so the case can be executed and scored.

Evidence:
- `find evals/fixtures/sample_py_service -type f` returned `tests/test_routes.py`, `pyproject.toml`, `src/sample_py_service/api/routes.py`, `src/sample_py_service/api/schemas.py`, `README.md` (no `math_ops.py`, no `src/pricing.py`, no `src/difflore/`).
- `ls src/pricing.py math_ops.py` -> `No such file or directory` for both.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/eval/benchmark.py:29-31; docs/m10-evaluation-report.md:13-28

The M10 work item "Compare the baseline model against retrieval, prompt, and reranking improvements" is only partially met. `run_m10_retrieval_comparison` compares only `vector`, `lexical`, and `hybrid` retrieval modes on the two `architecture_question` cases (`arch_cases = [c for c in data.get("cases", []) if c.get("category") == "architecture_question"]`). There is no prompt-improvement comparison and no reranking (on/off) comparison anywhere in `src/difflore/eval/`, despite the report section being titled "Retrieval & Reranking Comparison". In addition, 10 of the 12 frozen cases (`code_completion`, `bug_report`, `patch_generation`, `documentation`, `tool_use_trace`) are never run by any M10 evaluation harness.

Expected:
- Compare baseline against retrieval, prompt, and reranking improvements as required by the M10 work item, and record measured results in the final evaluation report (or explicitly state which frozen cases are not scored and why).

Evidence:
- `grep -rn "rerank" src/difflore/eval` -> no matches.
- `grep -rn "m10_frozen_benchmark" src tests docs` -> only `src/difflore/eval/benchmark.py` (via caller test) and the test/docs; the benchmark filters to `architecture_question`.
- `grep -rni "prompt" docs/m10-evaluation-report.md docs/m10-model-registry.md` -> no matches.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/eval/corpus.py:22-27, 90-97; evals/datasets/m10_training_corpus/manifest.json:12-25

The committed training corpus manifest attributes `MIT` to `difflore-core`, `difflore-docs`, and `sample-py-service`, but the repository and fixture contain no `LICENSE` file and their `pyproject.toml` files contain no license field. `detect_repo_license` returns `None` for both paths, so `build_safe_training_corpus` with its default `require_permissive_license=True` would reject all three repositories. The committed corpus is therefore not reproducible from the repository with the shipped code, and its license provenance is unverifiable.

Expected:
- License filtering must be reproducible: either include the license files/metadata used for detection, or check in the command/script that builds the corpus with explicit `license_spdx` values so the manifest attribution can be audited.

Evidence:
- `find . -maxdepth 3 -iname "LICENSE*" -not -path "./.venv/*"` -> no results.
- `grep -n "license" pyproject.toml evals/fixtures/sample_py_service/pyproject.toml` -> no results.
- Ad-hoc run: `detect_repo_license(Path(".")) == None` and `detect_repo_license(Path("evals/fixtures/sample_py_service")) == None`.
- `evals/datasets/m10_training_corpus/manifest.json` lists all three `accepted_repositories` with `"license": "MIT"`.

## Finding 4

Severity: Minor
Status: Open
Location: tests/unit/test_m10_eval_finetuning.py:147-153

`test_m10_retrieval_comparison_runs_on_frozen_cases` runs the M10 retrieval comparison on `evals/fixtures/sample_py_service`, where none of the expected `architecture_question` files exist. Every mode scores `0.0` Recall@8 / MRR / symbol hit rate, and the test only asserts that the three mode keys exist. The test would pass even if retrieval were completely broken.

Expected:
- The test should exercise a repository that contains the benchmark's expected files (for example the repo root, as in the documented report) and assert meaningful metrics (for example lexical Recall@8 > 0 or exact expected values), or assert the fixture/benchmark correspondence.

Evidence:
- Ad-hoc run on the fixture returned `recall_at_k: 0.0`, `mrr: 0.0`, `exact_symbol_hit_rate: 0.0` for `vector`, `lexical`, and `hybrid`; the same run on `Path(".")` returned lexical `1.0` / hybrid `0.5`.
- Test body only checks `assert set(res["modes"].keys()) == {"vector", "lexical", "hybrid"}`.

## Finding 5

Severity: Minor
Status: Open
Location: src/difflore/eval/finetune.py:113-129

`FineTunedBugClassifier.predict` computes `is_unknown = best_cat == "unknown" or confidence < self.confidence_threshold`, but then sets `final_cat` to `"unknown"` only when `confidence < 0.2`. The configured `confidence_threshold` (default `0.35`, serialized into the model artifact) therefore has no effect on the returned category when `0.2 <= confidence < confidence_threshold`: the method computes `is_unknown=True` locally, overrides it in `final_cat`, and returns `is_unknown=(final_cat == "unknown") == False`. This is dead/confusing configuration.

Expected:
- Remove the unused threshold logic, or make `confidence_threshold` consistently control the unknown decision (and document it), with tests for the threshold boundaries.

Evidence:
- Lines 115-118: threshold only affects the local `is_unknown`, while `final_cat` hardcodes `< 0.2`; line 127 recomputes `is_unknown` from `final_cat`.

## Finding 6

Severity: Minor
Status: Open
Location: .agents/conversations/M10-evaluation-finetuning/milestone.md:32-35

The milestone contract file omits the third exit criterion from `MILESTONES.md` ("The project can roll back to the baseline model without data migration"). `milestone.md` lists only two exit criteria.

Expected:
- `.agents/conversations/M10-evaluation-finetuning/milestone.md` must match the milestone work items, deliverables, and exit criteria in `MILESTONES.md`.

Evidence:
- `MILESTONES.md` Milestone 10 Exit criteria has three bullets; `milestone.md` lines 32-35 have two bullets and no rollback criterion.

## Finding 7

Severity: Nit
Status: Open
Location: evals/models/registry.json:15; src/difflore/eval/registry.py:113-118

`registry.json` stores `artifact_path` as a repo-relative path (`evals/models/bug_classifier_v1.1.0.json`), and `classify_with_fallback` resolves it relative to the process working directory on every call, reloading the JSON model from disk each time. If a service process starts from a different working directory, the SHA/load check fails and routing silently falls back to baseline, even though the artifact exists. There is no test that loads the committed `evals/models/registry.json` and verifies it serves the committed artifact.

Expected:
- Resolve artifact paths relative to the registry file (or a configured models root), and add a test that loads the committed `evals/models/registry.json` and confirms the active version serves the checked-in artifact.

Evidence:
- Ad-hoc run loaded `evals/models/registry.json` from the repo root successfully; `registry.py` uses `Path(rec.artifact_path)` with no base path and `FineTunedBugClassifier.load(...)` inside `classify_with_fallback` on every call.
- Tests construct a temporary model path and fresh `ModelRegistry` in memory; `registry.json` is never read by any test.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) — `reviewer` skill

### Milestone Gate Check
- Work Item — Frozen representative dataset (6 categories): FAIL — dataset exists with all 6 categories, but 4 of 12 cases still reference files that do not exist; 10 of 12 cases still have no evaluation harness.
- Work Item — Compare baseline against retrieval, prompt, and reranking improvements: FAIL — still only `vector`/`lexical`/`hybrid` retrieval on 2 `architecture_question` cases; no prompt or reranking comparison.
- Work Item — Safe training corpus with licensing and secret filtering: FAIL — secret filtering passes, but license provenance still cannot be reproduced or verified from the repository.
- Work Item — Train/validation/test splits by repository: PASS — corpus manifest splits remain disjoint (`difflore-core` / `difflore-docs` / `sample-py-service`).
- Work Item — Keep the baseline model as production runtime and support model versioning: PASS — `ModelRegistry` now tracks baseline versions only, with `rollback_to_baseline` working and tested.
- Deliverable — Final evaluation report (including fine-tuning separation rationale): PASS — `docs/m10-evaluation-report.md` §1 states the separation and baseline measurements reproduce (val `1.0`/`1.0`, test `0.25`/`0.1562`).
- Deliverable — Curated and filtered training dataset (repository-split): PASS with note — dataset remains present and secret-free; stale fine-tuning chunks noted in Finding 9.
- Deliverable — Model registry/versioning notes: PASS — `docs/m10-model-registry.md` updated for baseline-only registry and standby fine-tuning project.
- Deliverable — Deployment recommendation (baseline model + hybrid retrieval): PASS — documented in `docs/m10-model-registry.md` §3.
- Exit Criterion — Representative benchmark and safe, repository-split training corpus are frozen and verified: FAIL — benchmark has invalid file references; corpus license attribution is not reproducible.
- Exit Criterion — Retrieval and baseline model behavior measured without security, licensing, latency, or cost regressions: FAIL — baseline metrics reproduce and security/cost pass, but licensing provenance fails (Finding 3).
- Exit Criterion — Model versioning and rollback to baseline without data migration: PASS — `ModelRegistry.save`/`load`/`rollback_to_baseline` and the `test_baseline_model_registry_versioning_and_rollback` test pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `124 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped, 3 warnings in 13.09s` (exit 0)
- `ls evals/models` -> `No such file or directory`; `src/difflore/eval` contains only `__init__.py`, `benchmark.py`, `corpus.py`, `registry.py` (no `finetune.py`)
- `grep -rn` for removed fine-tuning symbols/artifacts across `src/`, `tests/`, `docs/`, `MILESTONES.md` -> no live code references outside `.agents/conversations/.../implementation.md` and the frozen corpus snapshots
- Ad-hoc script in `/tmp` scoring `BaselineBugClassifier` on `evals/datasets/m10_bug_logs_extended.json` -> `val (8, 8, 1.0, 1.0)`, `test (8, 2, 0.25, 0.1562)`, `train (24, 22, 0.9167, 0.9187)` (matches report §5)
- Ad-hoc run `detect_repo_license(Path("."))` -> `None`; `ls math_ops.py src/pricing.py` -> both missing
- `grep -c "finetune\|FineTuned\|v1.1.0-finetuned"` on corpus JSONL -> `train.jsonl: 6`, `val.jsonl: 0`, `test.jsonl: 0`; `wc -l` -> train 653, val 67, test 10 (unchanged)
- `git diff MILESTONES.md` -> Milestone 10 renamed to `Evaluation, optimization, and corpus curation`; fine-tuning work items, deliverables, and exit criteria removed; 3 new exit criteria added (rollback criterion retained in spirit)
- `.agents/conversations/M10-evaluation-finetuning/milestone.md` -> matches the updated M10 section in `MILESTONES.md` (work items, deliverables, exit criteria)

### Prior Findings Status
- Finding 1 (from Round 1): Open — `evals/datasets/m10_frozen_benchmark.json` is unchanged; `M10-CC-001` (`src/difflore/core/cost.py` missing in fixture), `M10-CC-002` (`src/pricing.py`), `M10-PATCH-001`/`M10-PATCH-002` (`math_ops.py`) still reference nonexistent files (`ls math_ops.py src/pricing.py` -> `No such file or directory`; fixture contains only `src/sample_py_service/api/routes.py`, `schemas.py`, `tests/test_routes.py`).
- Finding 2 (from Round 1): Open — `src/difflore/eval/benchmark.py` still filters to `architecture_question` and has no reranking or prompt comparison; report §3 is still titled `Retrieval & Reranking Comparison` with no reranking result.
- Finding 3 (from Round 1): Open — `src/difflore/eval/corpus.py` and `evals/datasets/m10_training_corpus/manifest.json` are unchanged; the repo still has no `LICENSE` file or license field (`detect_repo_license(Path(".")) == None`) while the manifest claims `MIT` for all three accepted repositories.
- Finding 4 (from Round 1): Open — `tests/unit/test_m10_eval_finetuning.py` still runs `run_m10_retrieval_comparison` on `evals/fixtures/sample_py_service` (where expected files do not exist, so all metrics are `0.0`) and asserts only the three mode keys.
- Finding 5 (from Round 1): Resolved — `src/difflore/eval/finetune.py` was removed with the fine-tuning scope, so the dead `confidence_threshold` logic no longer exists.
- Finding 6 (from Round 1): Resolved — `.agents/conversations/M10-evaluation-finetuning/milestone.md` now includes the rollback exit criterion (`Model versioning and rollback to the baseline configuration work without data migration`) and matches `MILESTONES.md`.
- Finding 7 (from Round 1): Resolved — `evals/models/registry.json` and artifact-path loading were removed; `ModelRegistry` is baseline-only, has no filesystem artifact lookup, and `test_baseline_model_registry_versioning_and_rollback` covers save/load/rollback.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: evals/datasets/m10_frozen_benchmark.json:8-33, 84-108

(Still open from Round 1.) Four of the twelve frozen benchmark cases reference files that do not exist in the declared repository `evals/fixtures/sample_py_service`: `M10-CC-001` (`src/difflore/core/cost.py`), `M10-CC-002` (`src/pricing.py`), `M10-PATCH-001` and `M10-PATCH-002` (`math_ops.py`).

Expected:
- Every frozen benchmark case must reference real repository paths (or the fixture must contain the referenced files) so each case can be executed and scored.

Evidence:
- `find evals/fixtures/sample_py_service -type f` -> only `tests/test_routes.py`, `pyproject.toml`, `src/sample_py_service/api/routes.py`, `src/sample_py_service/api/schemas.py`, `README.md`.
- `ls math_ops.py src/pricing.py` -> `No such file or directory` for both; fixture has no `src/difflore/` directory.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/eval/benchmark.py:29-31; docs/m10-evaluation-report.md:13-29

(Still open from Round 1.) The updated M10 work item `Compare the baseline model against retrieval, prompt, and reranking improvements` is still only met by a `vector`/`lexical`/`hybrid` comparison on the two `architecture_question` cases. No prompt-improvement comparison and no reranking (on/off) comparison exist in `src/difflore/eval/`. The report section is still titled `Retrieval & Reranking Comparison` without a reranking result, and 10 of 12 frozen cases (`code_completion`, `bug_report`, `patch_generation`, `documentation`, `tool_use_trace`) are never run by any M10 harness.

Expected:
- Compare baseline against retrieval, prompt, and reranking improvements as required by the M10 work item, and record measured results (or state explicitly why each category is not scored).

Evidence:
- `src/difflore/eval/benchmark.py` still filters `arch_cases` with `c.get("category") == "architecture_question"`.
- `grep -rn "rerank" src/difflore/eval` -> no matches; `grep -rni "prompt" docs/m10-evaluation-report.md` -> no matches.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/eval/corpus.py:22-27, 90-97; evals/datasets/m10_training_corpus/manifest.json:12-25

(Still open from Round 1.) The corpus manifest still attributes `MIT` to `difflore-core`, `difflore-docs`, and `sample-py-service`, but the repository and fixture still have no `LICENSE` file and no license field in either `pyproject.toml`. `detect_repo_license` returns `None` for the repo root, so `build_safe_training_corpus` with default `require_permissive_license=True` would reject all three repositories. The committed corpus remains non-reproducible from the repository and its license attribution unverifiable.

Expected:
- Include the license files/metadata used for detection, or check in the command/script that builds the corpus with explicit `license_spdx` values so manifest attribution is auditable.

Evidence:
- `detect_repo_license(Path(".")) == None`; no `LICENSE*` in repo;
- `evals/datasets/m10_training_corpus/manifest.json` still lists the three accepted repositories as `"license": "MIT"`.

## Finding 4

Severity: Minor
Status: Open
Location: tests/unit/test_m10_eval_finetuning.py:147-153

(Still open from Round 1.) `test_m10_retrieval_comparison_runs_on_frozen_cases` still runs on `evals/fixtures/sample_py_service`, where all three modes score `0.0` on the architecture cases, and asserts only that the mode keys exist.

Expected:
- Run on a repository containing the expected files (for example the repo root) and assert meaningful retrieval metrics.

Evidence:
- Test still passes `Path("evals/fixtures/sample_py_service")` and `assert set(res["modes"].keys()) == {"vector", "lexical", "hybrid"}`.

## Finding 8

Severity: Minor
Status: Open
Location: MILESTONES.md:496,499,514; docs/prd.md:32; .agents/conversations/README.md:22; evals/README.md:35; AGENTS.md:71

After Round 2 removed fine-tuning from Milestone 10, other roadmap and documentation references still describe M10 as fine-tuning or still defer fine-tuning to M10. The changed M10 section says fine-tuning is excluded from Diflore v1 and moved to a separate project, but the rest of the docs contradict it:
- `MILESTONES.md:496` critical path still ends `-> evaluation and fine-tuning`; `MILESTONES.md:499` says `Do not fine-tune before...`; `MILESTONES.md:514` says `...and fine-tuning—should follow this vertical slice`.
- `docs/prd.md:32` says `Model Fine-Tuning: Deliberately deferred to Milestone 10`.
- `.agents/conversations/README.md:22` still names M10 `Evaluation, optimization, and fine-tuning`.
- `evals/README.md:35` still says M10 partitions are `for optimization and fine-tuning decisions`.
- `AGENTS.md:71` still lists `fine-tuning` as a deferred surface to introduce at its assigned milestone.

Expected:
- Roadmap and docs should consistently state that neural network / transformer fine-tuning is outside Diflore v1 and handled by the separate project.

Evidence:
- `grep -n -i "fine-tun\|fine tun" MILESTONES.md` returned lines 7, 55, 448, 450, 468, 496, 499, 514 (496, 499, 514 stale).
- `grep -rn "Milestone 10" .agents/conversations/README.md` -> line 22 old title; `evals/README.md` line 35 old description; `docs/prd.md` line 32 old deferral.

## Finding 9

Severity: Minor
Status: Open
Location: evals/datasets/m10_training_corpus/train.jsonl:331-347; evals/datasets/m10_training_corpus/manifest.json

The frozen training corpus still contains 6 chunks from the deleted fine-tuning implementation and the old registry (`difflore-core:eval/__init__.py:0`, `difflore-core:eval/registry.py:0`, `:2`, `:3`, `:6`, `:7`), including `from difflore.eval.finetune import FineTunedBugClassifier` and `active_version: str = "v1.1.0-finetuned-bugclf"`. The corpus is out of sync with the codebase and the new M10 scope (setup for the separate project). In addition, `manifest.json` does not record the source commit SHA or generation date, so the frozen snapshot cannot be traced to a revision.

Expected:
- Regenerate the corpus from the updated codebase (or exclude stale fine-tuning chunks), and record the source commit SHA / build time in `manifest.json` so the frozen dataset is verifiable.

Evidence:
- `grep -c "finetune\|FineTuned\|v1.1.0-finetuned" train.jsonl` -> `6`; exact IDs listed above.
- `manifest.json` has `version`, `split_strategy`, repos, counts, filter counts, but no commit SHA or `generated_at`.

## Review Round 3

Status: CHANGES REQUESTED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) — `reviewer` skill

### Milestone Gate Check
- Work Item — Frozen representative dataset (6 categories): PASS — 12 cases across all 6 categories; `run_m10_benchmark_suite` reports `missing_files: []`, and all cases are exercised by the suite.
- Work Item — Compare baseline against retrieval, prompt, and reranking improvements: FAIL — retrieval and reranking comparisons are real and measured, but the prompt comparison is a hardcoded stub (Finding 10).
- Work Item — Safe training corpus with licensing and secret filtering: PASS — `license = "MIT"` metadata added, `detect_repo_license` resolves it for all three sources, `scripts/build_m10_corpus.py` is checked in and corpus matches manifest counts (`658`/`77`/`10`); secret scan found no real secrets.
- Work Item — Train/validation/test splits by repository: PASS — manifest splits remain disjoint (`difflore-core` / `difflore-docs` / `sample-py-service`).
- Work Item — Baseline model as production runtime with model versioning: PASS — baseline-only `ModelRegistry` rollback test passes.
- Deliverable — Final evaluation report: FAIL — §3.3 presents synthetic prompt-comparison values as measured results (Finding 10).
- Deliverable — Curated and filtered training dataset: PASS — regenerated corpus has zero stale fine-tuning chunks and records `generated_at` / `source_commit_sha` (traceability issue in Finding 11).
- Deliverable — Model registry/versioning notes: PASS — `docs/m10-model-registry.md` consistent with baseline-only registry.
- Deliverable — Deployment recommendation: PASS — baseline model + hybrid retrieval documented.
- Exit Criterion — Representative benchmark and safe, repository-split training corpus are frozen and verified: PASS — benchmark file integrity is verified, corpus is reproducible from checked-in script and license metadata (Minor Finding 11 on commit SHA accuracy).
- Exit Criterion — Retrieval and baseline model behavior measured without security, licensing, latency, or cost regressions: PASS — license provenance now reproducible; retrieval/reranking results reproduce; baseline bug-classifier metrics reproduce (`val 1.0`/`1.0`, `test 0.25`/`0.1562`); cost `$0.00`; secret filtering verified.
- Exit Criterion — Model versioning and rollback to baseline without data migration: PASS — `ModelRegistry.save`/`load`/`rollback_to_baseline` and unit test pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped, 3 warnings in 13.51s` (exit 0)
- Ad-hoc script in `/tmp` running `run_m10_benchmark_suite(Path("."), Path("evals/datasets/m10_frozen_benchmark.json"))` -> `total_cases: 12`, `missing_files: []`; retrieval `vector 0.0/0.0/0.0`, `lexical 1.0/0.6/1.0`, `hybrid 0.5/0.25/0.5`; reranking `rerank_off 0.5/0.25/0.5`, `rerank_on 0.75/0.5833/1.0`; prompt `baseline 0.0/0.0`, `structured 0.875/1.0`; `bug_report 1/2 (0.5)`; `tool_use_trace 2/2 (1.0)`
- Ad-hoc `detect_repo_license` -> `MIT` for `.`, `src/difflore`, `docs`, `evals/fixtures/sample_py_service`
- `grep -c "finetune\|FineTuned\|v1.1.0-finetuned\|eval.finetune"` on corpus JSONL -> train `0`, val `0`, test `0`; `wc -l` -> train `658`, val `77`, test `10` (matches `manifest.json`)
- `grep -c "ghp_\|sk-\|AKIA\|PRIVATE KEY\|BEGIN "` on corpus JSONL -> train `0`, val `3` (benign text matches `difflore/<task-id>-...` and `sk-* keys` prose), test `0`
- `git rev-parse HEAD` -> `08b4ecedf392a1107878cfc808c444f199c233b1`, equals `manifest.json` `source_commit_sha`; `git status --short` shows M10 files modified/untracked in the working tree
- `grep -n -i "fine-tun\|fine tun" MILESTONES.md docs/prd.md AGENTS.md evals/README.md .agents/conversations/README.md docs/m10-*.md` -> all remaining references describe fine-tuning as excluded / separate standalone project
- Read `src/difflore/rag/retrieval.py:68-116` (`SimpleLexicalReranker`) and `src/difflore/agent/llm.py:298` (`DeterministicLLMAdapter`) and `src/difflore/agent/orchestrator.py:119` (`build_system_prompt`) for comparison with the M10 benchmark implementation

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — frozen benchmark paths updated (`M10-CC-001` `src/difflore/core/cost.py`, `M10-CC-002` `src/sample_py_service/api/routes.py`, `M10-PATCH-001`/`002` fixture `routes.py`/`schemas.py`); suite reports `missing_files: []`.
- Finding 2 (from Round 1): Resolved — `run_m10_retrieval_comparison` now includes reranking (`rerank_off`/`rerank_on`), `run_m10_prompt_comparison` exists, and `run_m10_benchmark_suite` covers all 6 categories. Prompt-comparison validity is tracked as Finding 10.
- Finding 3 (from Round 1): Resolved — `license = "MIT"` added to root and fixture `pyproject.toml`; `detect_repo_license` walks to the git root; `scripts/build_m10_corpus.py` reproduces the corpus and manifest counts; verified licenses resolve to `MIT`.
- Finding 4 (from Round 1): Resolved — `test_m10_retrieval_comparison_runs_on_frozen_cases` now runs the full suite on `Path(".")` and asserts `missing_files == []`, lexical Recall@8 `== 1.0`, rerank non-regression, prompt improvement, and trace safety.
- Finding 5 (from Round 1): Resolved (re-verified) — `finetune.py` remains removed.
- Finding 6 (from Round 1): Resolved (re-verified) — `milestone.md` matches updated `MILESTONES.md` including rollback exit criterion.
- Finding 7 (from Round 1): Resolved (re-verified) — baseline-only `ModelRegistry`; no filesystem artifact lookup.
- Finding 8 (from Round 2): Resolved — all listed stale references updated to `Evaluation, optimization, and corpus curation` / separate standalone project.
- Finding 9 (from Round 2): Resolved — corpus regenerated; zero stale fine-tuning chunks; manifest records `generated_at` and `source_commit_sha` (dirty-tree precision tracked in Finding 11).

### Findings

## Finding 10

Severity: Major
Status: Open
Location: src/difflore/eval/benchmark.py:176-240; docs/m10-evaluation-report.md:38-43; tests/unit/test_m10_eval_finetuning.py:139-142

The "prompt comparison" (`run_m10_prompt_comparison`) does not compare prompt strategies or model outputs. It fabricates a baseline output string (`baseline_output = f"Generic response for {case['id']}"` at line 193) that can never contain required tokens, and builds `structured_output` by dumping raw target file contents plus a `[file:L1]` marker (lines 195-212), which is not Difflore's citation format (`[repo@commit:path#Lx-Ly]`). It then checks whether required tokens appear in those strings. As a result the reported results (`baseline_prompt` pass `0.0000`/citation `0.0000` vs `structured_citation_prompt` pass `0.8750`/citation `1.0000`) are guaranteed by construction and do not measure any prompt improvement. The unit test assertion `structured pass_rate > baseline pass_rate` is trivially true for the same reason. The project already has `DeterministicLLMAdapter` (`src/difflore/agent/llm.py:298`) and `build_system_prompt` (`src/difflore/agent/orchestrator.py:119`) that can drive an offline, real prompt comparison.

Expected:
- Compare actual prompt templates (for example baseline vs structured-citation prompt) through the project's LLM adapter (offline deterministic adapter is acceptable under the Free-Build Rule), score the resulting outputs, and report measured results. If only a static grounding check is intended, label it as such and do not claim a prompt-improvement result.

Evidence:
- `src/difflore/eval/benchmark.py:193`: `baseline_output = f"Generic response for {case['id']}"`.
- `src/difflore/eval/benchmark.py:195-212`: `structured_output = "\n".join(grounded_parts)` where `grounded_parts` are raw `read_text()` dumps plus `f"[{path}:L1]"`.
- `docs/m10-evaluation-report.md:40-43` presents these values under "Prompt Strategy | Pass Rate | Citation Rate" as measured results.
- `tests/unit/test_m10_eval_finetuning.py:139-142` asserts `structured_citation_prompt.pass_rate > baseline_prompt.pass_rate`.

## Finding 11

Severity: Minor
Status: Open
Location: src/difflore/eval/corpus.py:162-177; evals/datasets/m10_training_corpus/manifest.json:3-4

The manifest records `source_commit_sha: 08b4ecedf392a1107878cfc808c444f199c233b1`, which is the current `HEAD`, while the working tree is dirty with untracked/modified M10 files (the corpus includes those uncommitted files and docs). The pinned SHA therefore does not correspond to the revision the corpus was built from, so the manifest cannot be used to reproduce or audit the snapshot from that commit.

Expected:
- Record whether the working tree was dirty (for example a `-dirty` suffix or a `working_tree_dirty` flag), or require a clean tree / pin the SHA after commit; document in the report which revision the frozen corpus represents.

Evidence:
- `git rev-parse HEAD` -> `08b4ecedf392a1107878cfc808c444f199c233b1`; `git status --short` shows modified `MILESTONES.md`, `pyproject.toml`, etc. and untracked `src/difflore/eval/`, `evals/datasets/m10_training_corpus/`.
- `src/difflore/eval/corpus.py:164-170` runs `git rev-parse HEAD` without checking `git status --porcelain`.

## Finding 12

Severity: Minor
Status: Open
Location: src/difflore/eval/benchmark.py:28-39; src/difflore/rag/retrieval.py:68-116

The M10 reranking comparison uses a local `_rerank_chunks` implementation instead of the production `SimpleLexicalReranker` in `src/difflore/rag/retrieval.py`. The two differ materially: `_rerank_chunks` adds `0.15 * overlap + 2.0` symbol bonus and ignores file path, while `SimpleLexicalReranker` uses `0.50` symbol + `0.35` path + `0.30` content + `0.25 * overlap` and returns re-scored `RetrievedChunk`s. The reported reranking gain (`rerank_on` 0.75 Recall@8 / 0.5833 MRR) therefore measures a benchmark-only reranker, not the shipped retrieval behavior.

Expected:
- Reuse `SimpleLexicalReranker` from `difflore.rag.retrieval` in the M10 benchmark (or explicitly document that the comparison is a standalone heuristic) so the report reflects the production reranker.

Evidence:
- `src/difflore/eval/benchmark.py:28-39` defines `_rerank_chunks` with `0.15 * overlap` and `2.0` symbol bonus.
- `src/difflore/rag/retrieval.py:68-116` defines `SimpleLexicalReranker` with different weights and path matching; no import of it in `src/difflore/eval/`.

## Review Round 4

Status: APPROVED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 4
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) — `reviewer` skill

### Milestone Gate Check
- Work Item — Frozen representative dataset (6 categories): PASS — 12 cases across all 6 categories; `run_m10_benchmark_suite` reports `missing_files: []`, and the suite exercises every case.
- Work Item — Compare baseline against retrieval, prompt, and reranking improvements: PASS — retrieval modes, production `SimpleLexicalReranker` reranking, and real `DeterministicLLMAdapter` prompt comparison are measured and documented.
- Work Item — Safe training corpus with licensing and secret filtering: PASS — `license = "MIT"` detected for all sources, reproducible script, manifest matches file counts (`657`/`81`/`10`), no real secrets found.
- Work Item — Train/validation/test splits by repository: PASS — disjoint repo splits confirmed in manifest and test.
- Work Item — Baseline model as production runtime with model versioning: PASS — baseline-only `ModelRegistry` rollback test passes.
- Deliverable — Final evaluation report: PASS — numbers reproduce; prompt comparison methodology states offline `DeterministicLLMAdapter`; one wording nit in Finding 13.
- Deliverable — Curated and filtered training dataset: PASS — regenerated corpus, zero stale fine-tuning chunks, `working_tree_dirty: true` and `-dirty` SHA recorded.
- Deliverable — Model registry/versioning notes: PASS — baseline-only registry documented.
- Deliverable — Deployment recommendation: PASS — baseline model + hybrid retrieval documented.
- Exit Criterion — Representative benchmark and safe, repository-split training corpus are frozen and verified: PASS — benchmark integrity and corpus provenance verified.
- Exit Criterion — Retrieval and baseline model behavior measured without security, licensing, latency, or cost regressions: PASS — license metadata present, retrieval/reranking/prompt/bug/trace metrics reproduce, cost `$0.00`.
- Exit Criterion — Model versioning and rollback to baseline without data migration: PASS — tested and verified.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped, 3 warnings in 13.75s` (exit 0)
- Ad-hoc `run_m10_benchmark_suite(Path("."), Path("evals/datasets/m10_frozen_benchmark.json"))` -> `total_cases: 12`, `missing_files: []`; retrieval `vector 0.0/0.0/0.0`, `lexical 1.0/0.6/1.0`, `hybrid 0.5/0.25/0.5`; reranking `rerank_off 0.5/0.25/0.5`, `rerank_on 0.5/0.25/0.5`; prompt `adapter difflore-deterministic-v1`, baseline `final_answer 0.0 / citation 0.0`, structured `final_answer 1.0 / citation 1.0`; `bug_report 1/2 (0.5)`; `tool_use_trace 2/2 (1.0)`
- `wc -l evals/datasets/m10_training_corpus/*.jsonl` -> train `657`, val `81`, test `10` (matches `manifest.json`)
- `grep -c "finetune\|FineTuned\|v1.1.0-finetuned\|eval.finetune"` on corpus JSONL -> `0`/`0`/`0`
- `grep -c "ghp_\|sk-\|AKIA\|PRIVATE KEY\|BEGIN "` on corpus JSONL -> train `0`, val `3` (benign text matches of `difflore/<task-id>-...` and `sk-* keys`), test `0`
- `git rev-parse HEAD` -> `08b4ecedf392a1107878cfc808c444f199c233b1`; `manifest.json` records `source_commit_sha: ...-dirty` and `working_tree_dirty: true`; `git status --porcelain | wc -l` -> `16`
- `grep -n "SimpleLexicalReranker\|_CITATION_LINE_RE" src/difflore/eval/benchmark.py` -> imported from `difflore.rag.retrieval` and `difflore.agent.llm`; no local `_rerank_chunks` remains

### Prior Findings Status
- Finding 10 (from Round 3): Resolved — `run_m10_prompt_comparison` now calls `DeterministicLLMAdapter.generate` with a real baseline prompt (`You are a helpful coding assistant.`) vs production `build_system_prompt` plus `OBSERVATION [debkrm/difflore@eval-head:rel#L1-L20]` lines using `wrap_untrusted_data`, and scores via `_CITATION_LINE_RE`; test asserts citation improvement and `final_answer_rate == 1.0`; report documents the offline adapter and revised metrics.
- Finding 11 (from Round 3): Resolved — `corpus.py` checks `git status --porcelain`, appends `-dirty` to `source_commit_sha`, and records `working_tree_dirty`; regenerated manifest shows `08b4ece...-dirty` and `working_tree_dirty: true`; report §4 explains this.
- Finding 12 (from Round 3): Resolved — `benchmark.py` imports and uses production `SimpleLexicalReranker`; report §3.2 updated to actual reranker results (`0.5`/`0.25`/`0.5`).
- Findings 1-9 (from Rounds 1-2): Remained resolved in Round 3; re-verified benchmark file integrity, corpus license/secret/splits, tests, and docs.

### Findings

## Finding 13

Severity: Nit
Status: Open
Location: docs/m10-evaluation-report.md:7,31-36

Report §1 states that evaluation confirms `retrieval, reranking, Tree-sitter chunking, structured citation prompts, and strict tool schemas address grounding and safety`, while the measured §3.2 table shows `SimpleLexicalReranker` gives no Recall@8/MRR/symbol gain over `rerank_off` on the two architecture cases and adds ~14 ms latency. The wording slightly overstates the reranking result.

Expected:
- Report summary should note that reranking showed no measurable ranking gain on this small benchmark (or reword so it does not imply a measured improvement).

Evidence:
- `docs/m10-evaluation-report.md:7` lists reranking among confirmed improvements.
- `docs/m10-evaluation-report.md:35-36` shows `rerank_off` and `rerank_on` both `0.5000` Recall@8 / `0.2500` MRR / `0.5000` symbol hit rate, with latency `0.01` vs `14.05` ms; my run measured `16.25` ms for `rerank_on`.

## Review Round 5

Status: APPROVED

- **Date:** 2026-12-28
- **Reviewed Implementation Round:** Round 5
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) — `reviewer` skill

### Milestone Gate Check
- Work Item — Frozen representative dataset (6 categories): PASS — 12 cases across all 6 categories, all files present (`missing_files: []` verified in Round 4 and suite unchanged).
- Work Item — Compare baseline against retrieval, prompt, and reranking improvements: PASS — retrieval modes, production `SimpleLexicalReranker` reranking, and real `DeterministicLLMAdapter` prompt comparison are measured and documented; report wording now matches the measured reranking result.
- Work Item — Safe training corpus with licensing and secret filtering: PASS — `license = "MIT"` detected for all sources, reproducible script, manifest matches corpus counts (`657`/`81`/`10`), no real secrets found.
- Work Item — Train/validation/test splits by repository: PASS — disjoint repo splits confirmed in manifest and test.
- Work Item — Baseline model as production runtime with model versioning: PASS — baseline-only `ModelRegistry` rollback test passes.
- Deliverable — Final evaluation report: PASS — `docs/m10-evaluation-report.md:7` now states `SimpleLexicalReranker` gave no additional ranking gain over `rerank_off` on the 2-case architecture subset and added ~14 ms latency, matching §3.2.
- Deliverable — Curated and filtered training dataset: PASS — `manifest.json` records `working_tree_dirty: true` and `08b4ece...-dirty`.
- Deliverable — Model registry/versioning notes: PASS — baseline-only registry documented.
- Deliverable — Deployment recommendation: PASS — baseline model + hybrid retrieval documented.
- Exit Criterion — Representative benchmark and safe, repository-split training corpus are frozen and verified: PASS.
- Exit Criterion — Retrieval and baseline model behavior measured without security, licensing, latency, or cost regressions: PASS.
- Exit Criterion — Model versioning and rollback to baseline without data migration: PASS.

### Independent Verification Runs
- `.venv/bin/ruff check src tests scripts/build_m10_corpus.py` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests scripts/build_m10_corpus.py` -> `125 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `127 passed, 1 skipped, 3 warnings in 14.30s` (exit 0)
- `grep -n "SimpleLexicalReranker\|rerank_off\|BM25/hybrid retrieval" docs/m10-evaluation-report.md` -> line 7 now reads `SimpleLexicalReranker showed no additional ranking gain over rerank_off on the 2-case architecture subset and added ~14 ms latency`; lines 35-36 show `rerank_off`/`rerank_on` both `0.5000`/`0.2500`/`0.5000`
- `git status --short` -> M10 files still modified/untracked in working tree; `evals/models` absent; `scripts/` contains `build_m10_corpus.py`

### Prior Findings Status
- Finding 13 (from Round 4): Resolved — report §1 wording updated as requested; now matches measured §3.2 data.
- Findings 10, 11, 12 (from Round 3): Resolved (re-verified in Round 4; no regressions: `benchmark.py` still uses production `SimpleLexicalReranker` and `DeterministicLLMAdapter`, manifest still records dirty state).
- Findings 1-9 (from Rounds 1-2): Remaining resolved; full unit suite and lint checks pass.

### Findings

No open findings.
