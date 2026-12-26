## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Error-log ingestion and normalization: PASS — `normalize_error_log` (`src/difflore/fix/log_normalizer.py:51-106`) redacts secrets, strips ANSI/timestamps/hex addresses, extracts Python/JS stack frames, and bounds input bytes; unit test passes.
- Work item — Baseline bug-type classifier for the seven categories: PASS — `BaselineBugClassifier` covers all 7 categories plus `unknown/needs investigation` with confidence and evidence signals.
- Work item — Measure classical/pretrained baseline before custom training: PASS (with Minor Finding 3) — `evaluate_bug_classifier` and `docs/m05-bug-classifier-eval.md` exist and run; the reported 1.0 scores are in-sample only.
- Work item — Repository tools for test discovery, targeted test selection, and test-log retrieval: PASS (with Minor Finding 4) — `discover_tests`, `select_tests`, and `get_test_logs` are registered as `READ_ONLY` in `build_fix_tool_registry`; integration test passes.
- Work item — Patch-generation step returning a unified diff: PASS — `FixService.diagnose` extracts `unified_diff` from LLM JSON and stores valid diffs as artifacts.
- Work item — Static validation of generated patches: FAIL — validation skips applicability/syntax checks for every target that is not in the retrieved citations (Finding 2).
- Work item — Keep `/fix` in proposal mode (diagnosis, root cause, diff, test plan): PASS — `FixService`, `POST /api/v1/fix`, and Discord `/fix` return diagnosis, citations, diff, and test plan; invalid diffs are discarded; no code path writes to the repository.
- Work item — Record classifier confidence and allow `unknown/needs investigation`: PASS (with Major Finding 1) — confidence and label are returned, but unknown classification does not abstain when retrieval returns results.
- Deliverable — Bug-log dataset and classifier evaluation: PASS (see Minor Finding 3) — `evals/datasets/m05_bug_logs.json` (16 cases) and `docs/m05-bug-classifier-eval.md` exist.
- Deliverable — `/fix` diagnosis flow: FAIL — flow exists end-to-end, but the insufficient-evidence/low-confidence fallback contract is not met (Finding 1).
- Deliverable — Reviewable patch output with file and line references: PASS — response includes `proposed_diff`, `touched_files`, `diff_sha256`, `artifact_ref`, and line-ranged citations.
- Deliverable — Test-selection and test-plan generation: PASS — `select_tests` ranks test files and suggests a command; `FixService` returns `selected_tests` and `test_plan`.
- Exit criterion — Diagnose curated failures and explain evidence: PASS (offline only) — e2e diagnoses `assertion_test_failure` with citations and validated diff using `DeterministicLLMAdapter`; live Ollama/Discord not exercised.
- Exit criterion — Generated patches are never applied without explicit approval: PASS — fix modules have no repository write path (only artifact storage write at `src/difflore/fix/service.py:339`); e2e asserts the repo file is unchanged.
- Exit criterion — Report insufficient evidence instead of inventing a fix: FAIL — unknown/low-confidence errors on an indexed repository produce `status="diagnosed"` with a proposed diff and no `missing_evidence` (Finding 1).
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces introduced; local Ollama adapter remains default; untrusted log/context wrapped with `wrap_untrusted_data`; no secrets in new files; new tests are unit/integration/e2e under existing folders.

### Independent Verification Runs
- `.venv/bin/pytest tests -q` -> `73 passed, 1 skipped, 2 warnings in 3.75s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py` (live services env vars unset)
- `.venv/bin/pytest tests/unit/test_fix_normalizer_classifier_patcher.py tests/integration/test_fix_service_and_tools.py tests/e2e/test_fix_api_e2e.py -v` -> `7 passed, 2 warnings in 1.01s` (exit 0)
- `.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs.json'), indent=2))"` -> `total_cases=16, correct=16, accuracy=1.0, macro_f1=1.0` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `83 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- Inline `/tmp` script (removed after run) seeding an indexed repo, calling `FixService.diagnose` with log `"Something went wrong during processing. Please check logs."` and a scripted diff -> `UNKNOWN_LOG_RESULT: diagnosed unknown 0.0 patch_valid= True proposed_diff_set= True missing_evidence= []`
- Inline call `validate_unified_diff` with diff target `src/ghost.py` (absent from `indexed_files`), mismatched context, invalid Python syntax -> `MISSING_TARGET_VALIDATION: True [] ['src/ghost.py']`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/fix/service.py:196-224

Low classifier confidence / `unknown` classification does not trigger abstention when retrieval returns any result. The insufficient-evidence branch requires `not search_res.results` in addition to `classification.is_unknown or not norm.stack_frames`. Hybrid retrieval returns top-k chunks for any indexed repository, so an unknown or low-confidence error log on a non-empty repo always goes to the LLM, and a returned diff is accepted and returned with `status="diagnosed"`, `missing_evidence=[]`, and even `diagnosis_confidence="high"` when citations exist. This violates the PRD `/fix` fallback contract ("Insufficient evidence or low classifier confidence -> report `unknown/needs investigation` with missing evidence checklist instead of inventing a speculative patch") and M05 exit criterion 3 ("The system reports when evidence is insufficient instead of inventing a fix").

Expected:
- Treat `classification.is_unknown` / low classifier confidence (and missing stack frames when no strong signal exists) as an abstention condition independent of whether retrieval returned weak matches; return `status="insufficient_evidence"` with a `missing_evidence` checklist and no `proposed_diff`.
- Do not downgrade the abstention check to "empty retrieval results only".
- Add an integration test with an indexed repository, an unknown/low-confidence log, and a scripted LLM diff that asserts `status=="insufficient_evidence"`, `proposed_diff is None`, and `missing_evidence` is non-empty.

Evidence:
- `service.py:197`: `if not search_res.results and (classification.is_unknown or not norm.stack_frames):`.
- Existing integration test (`tests/integration/test_fix_service_and_tools.py:268-295`) only exercises abstention against `empty_repo`, so it does not cover an indexed repository.
- Inline `/tmp` run: indexed repo + log `"Something went wrong during processing. Please check logs."` + scripted diff -> `status=diagnosed`, `bug_category=unknown`, `classifier_confidence=0.0`, `patch_valid=True`, `proposed_diff` set, `missing_evidence=[]`.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/fix/patcher.py:137-148; src/difflore/api/routes/v1/fix.py:29-41; src/difflore/fix/service.py:236-260

Static patch validation silently accepts diffs for files that have no verified content. In `validate_unified_diff`, when `source_text is None` (file not in `repo_dir` or `indexed_files`), the loop executes `continue` and skips both context-line verification and Python `ast.parse` syntax validation. From the API route, `repo_dir` is never populated, and `indexed_files` is built only from `search_res.assembled.citations`, so any diff touching a path outside the top retrieved citations is marked `patch_valid=True` without checking file existence, context applicability, or syntax. The PRD `/fix` contract requires static validation "(syntax/patch applicability check) against the pinned commit" and the deliverable requires reviewable patch output with accurate file references.

Expected:
- When any repository/indexed content is available (`repo_dir` or `indexed_files`), reject diffs whose target file cannot be verified (unless a dedicated "new file" case is explicitly supported), and never report `patch_valid=True` for an unverified Python patch.
- Build patch-validation content for the branch's indexed files (or limit validation claims) instead of only the retrieved citation files, and cover this with a test.
- Add a unit test asserting that a diff to a path absent from `indexed_files` with mismatched context fails validation.

Evidence:
- `patcher.py:139-146`: `elif indexed_files is not None and fp in indexed_files: ...` then `if source_text is None: continue`.
- `routes/v1/fix.py:29-41`: `FixRequestParams(...)` never sets `repo_dir`.
- Inline call: `validate_unified_diff(diff_to_ghost_py, indexed_files={"src/calc.py": ...})` -> `valid=True`, `errors=[]`, `touched_files=['src/ghost.py']` for a diff with nonexistent context line and invalid Python `def broken(:`.

## Finding 3

Severity: Minor
Status: Open
Location: docs/m05-bug-classifier-eval.md:5-25; evals/datasets/m05_bug_logs.json; src/difflore/fix/classifier.py:39-144

The classifier evaluation is fully in-sample. The 16 dataset cases were used to tune the hand-written category patterns and thresholds, and `evaluate_bug_classifier` scores the same 16 cases, so the reported `1.0000` accuracy and macro F1 do not show generalization. M05 work items state "Start with classical or pretrained baselines and measure them before custom training", and the evaluation doc presents the 1.0 result without noting the in-sample limitation.

Expected:
- Document that the current 1.0 result is in-sample/tuning-set performance, or add a small held-out set (or train/held-out split) and report both.
- Note the dataset size/coverage limits in the eval report.

Evidence:
- `docs/m05-bug-classifier-eval.md:5-8` lists the 16 cases with no held-out split; `classifier.py:235-289` classifies the same dataset with no split.
- Independent run reproduced `accuracy=1.0`, `macro_f1=1.0` on all 16 cases.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/tools/fix_tools.py:140-190

`get_test_logs` does not enforce repository ownership when `ctx.db is None`. With an `artifact_ref`, the code checks `IndexingJob.repository_id == ctx.repository_id` only inside `if ctx.db is not None`; with no DB session, any readable artifact path under the storage root is returned (path-traversal is blocked, but cross-repository reads are not). The tool is read-only but tenant isolation should not depend on DB availability.

Expected:
- Refuse artifact retrieval when repository-scoped authorization cannot be checked, or verify the artifact path belongs to an allowlisted repository prefix.

Evidence:
- `fix_tools.py:148-164`: ownership query is skipped when `ctx.db is None`; the subsequent `storage.read_bytes(ref)` proceeds.
- `get_test_logs` falls through to `"No database session available..."` only for the listing branch (`fix_tools.py:190`), not for `artifact_ref` reads.

## Finding 5

Severity: Minor
Status: Open
Location: README.md:63-92; evals/README.md:8-14

The new `/fix` flow and M05 dataset are not documented in the project docs. README still has only a Milestone 4 `/ask` section (no `POST /api/v1/fix` example or Discord `/fix` usage), and `evals/README.md` lists only the M00 dataset and still labels Milestone 5 as "Planned" even though `evals/datasets/m05_bug_logs.json` and `docs/m05-bug-classifier-eval.md` exist.

Expected:
- Add a short `/fix` usage section (API example and Discord `/fix`) to README, and list `datasets/m05_bug_logs.json` in `evals/README.md` (consistent with how M03/M04 were documented).

Evidence:
- `grep -rn -iE "discord|/fix|fix" README.md` returns only Milestone 4 `/ask` lines.
- `evals/README.md:11-12` has only `m00_baseline_benchmark.json` in the table and "Planned Milestone 5".

## Finding 6

Severity: Nit
Status: Open
Location: src/difflore/fix/

The new `src/difflore/fix/` package has no `__init__.py`, while every other package under `src/difflore/` (`agent`, `api`, `bot`, `storage`, `tools`) includes one. Imports work through namespace packages and tests pass, but this is inconsistent with project layout.

Expected:
- Add an empty or docstring `src/difflore/fix/__init__.py` (and keep `setuptools.packages.find` behavior unchanged).

Evidence:
- `ls src/difflore/fix/` -> `classifier.py`, `log_normalizer.py`, `patcher.py`, `service.py`, `__pycache__` only.
- `ls src/difflore/bot src/difflore/tools src/difflore/api src/difflore/storage` shows `__init__.py` in each.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Error-log ingestion and normalization: PASS — unchanged and unit test passes.
- Work item — Baseline bug-type classifier for the seven categories: PASS — all 7 categories plus `unknown/needs investigation` with confidence and evidence signals.
- Work item — Measure classical/pretrained baseline before custom training: PASS — in-sample (16 cases) and held-out (8 cases) evaluations both run and are documented in `docs/m05-bug-classifier-eval.md`, including the in-sample limitation and dataset size note.
- Work item — Repository tools for test discovery, targeted test selection, and test-log retrieval: PASS — read-only tools unchanged; `get_test_logs` now fails closed without a DB session for ownership checks (`src/difflore/tools/fix_tools.py:148-151`).
- Work item — Patch-generation step returning a unified diff: PASS — `FixService.diagnose` unchanged.
- Work item — Static validation of generated patches: PASS — `validate_unified_diff` now rejects targets missing from `repo_dir`/`indexed_files` (`src/difflore/fix/patcher.py:144-149`); `FixService` builds `indexed_files` from all branch chunks (`src/difflore/fix/service.py:239-267`); unit test covers the ghost-file case.
- Work item — Keep `/fix` in proposal mode (diagnosis, root cause, diff, test plan): PASS — proposal-only flow unchanged; repository is never written.
- Work item — Record classifier confidence and allow `unknown/needs investigation`: PASS — abstention now triggers on `classification.is_unknown or not search_res.results` (`src/difflore/fix/service.py:197`).
- Deliverable — Bug-log dataset and classifier evaluation: PASS — tuning set, held-out set, and eval report exist and match actual runs.
- Deliverable — `/fix` diagnosis flow: PASS — `/api/v1/fix`, Discord `/fix`, and `FixService` work; abstention fixed.
- Deliverable — Reviewable patch output with file and line references: PASS — diff, touched files, hash, artifact, and line-ranged citations present.
- Deliverable — Test-selection and test-plan generation: PASS — `select_tests` and `test_plan` present.
- Exit criterion — Diagnose curated failures and explain evidence: PASS (offline only) — e2e diagnoses `assertion_test_failure` with citations and validated diff; live Ollama/Discord not exercised.
- Exit criterion — Generated patches are never applied without explicit approval: PASS — no repository write path in fix modules; e2e asserts the repo file is unchanged.
- Exit criterion — Report insufficient evidence instead of inventing a fix: PASS — unknown/low-confidence or empty-retrieval diagnosis returns `insufficient_evidence`, `proposed_diff=None`, and non-empty `missing_evidence` on both indexed and empty repositories (integration test `res_unknown_indexed` passes).
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces; local Ollama adapter remains default; no secrets committed; README and evals docs updated.

### Independent Verification Runs
- `.venv/bin/pytest tests -q` -> `73 passed, 1 skipped, 2 warnings in 3.76s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py` (live services env vars unset)
- `.venv/bin/pytest tests/unit/test_fix_normalizer_classifier_patcher.py tests/integration/test_fix_service_and_tools.py tests/e2e/test_fix_api_e2e.py -v` -> `7 passed, 2 warnings in 0.95s` (exit 0)
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `84 files already formatted` (exit 0)
- `docker compose config -q` -> exit 0
- `.venv/bin/python -c "import json; from difflore.fix.classifier import evaluate_bug_classifier; print(json.dumps(evaluate_bug_classifier('evals/datasets/m05_bug_logs_holdout.json'), indent=2))"` -> `total_cases=8, correct=8, accuracy=1.0, macro_f1=1.0` (exit 0)
- Inline `/tmp` call `validate_unified_diff` with diff to `src/ghost.py` absent from `indexed_files` -> `GHOST_VALID: False ["Target file 'src/ghost.py' not found in repository or indexed branch for validation"]`
- Inline `ServiceUnavailableError("x").error_code` -> `service_unavailable`

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `service.py:197` now abstains on `classification.is_unknown or not search_res.results`; integration test at `tests/integration/test_fix_service_and_tools.py:285-298` passes and asserts `insufficient_evidence` on an indexed repo with `proposed_diff is None` and non-empty `missing_evidence`.
- Finding 2 (from Round 1): Resolved — `patcher.py:144-149` rejects targets absent from `repo_dir`/`indexed_files`; `service.py:239-267` builds `indexed_files` from all branch `CodeChunk` rows; unit test `ghost_diff` passes and inline check returns `valid=False` with the missing-target error.
- Finding 3 (from Round 1): Resolved — `evals/datasets/m05_bug_logs_holdout.json` (8 cases) added, `docs/m05-bug-classifier-eval.md` documents the in-sample vs held-out split and dataset size limitations; independent run reports `8/8` held-out.
- Finding 4 (from Round 1): Resolved — `run_get_test_logs` raises `ServiceUnavailableError` when `artifact_ref` is requested with `ctx.db is None` (`fix_tools.py:148-151`); integration test asserts `ok=False` with `error_code=="service_unavailable"`.
- Finding 5 (from Round 1): Resolved — `README.md:93-104` documents `/api/v1/fix` and Discord `/fix`; `evals/README.md:13-14` lists `m05_bug_logs.json` and `m05_bug_logs_holdout.json`, and Milestone 5 is no longer listed as planned.
- Finding 6 (from Round 1): Resolved — `src/difflore/fix/__init__.py` exists with a package docstring.

### Findings

No open findings.
