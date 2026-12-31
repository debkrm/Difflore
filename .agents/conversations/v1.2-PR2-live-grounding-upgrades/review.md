## Review Round 1

Status: APPROVED

- **Date:** 2026-12-31
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Port line-numbered file views and improved diff-generation prompts into `fix/`, `pr/`, `docs/`: PASS — All three services render 1-indexed `N: ` file views (`src/difflore/agent/orchestrator.py:82-115` via `build_numbered_file_views()`) and instruct the model to compute `@@` hunks from `N: ` prefixes without copying them into diff lines (`fix/service.py:276-289`, `pr/service.py:248-260`, `docs/service.py:399-411`). Nested-brace JSON and fenced diffs parse through `extract_json_dict()` (`agent/llm.py:677-699`) and `extract_unified_diff()` (`fix/patcher.py:28-52`).
- Work Item 1 — Fix overlapping-chunk reconstruction in `PrService`: PASS — `PrService.propose_change()` now builds `indexed_files` before generation via `load_branch_files()` → `reconstruct_files_from_chunks()` (line-accurate placement by `start_line`, `docs/discovery.py:182-239`, `pr/service.py:206-227`). Integration test with overlapping module + function chunks validates a diff at true line `@@ -7,2 +7,2 @@`; e2e canned hunk corrected from `@@ -1,4` to `@@ -10,4`, which matches line 10 of `evals/fixtures/sample_py_service/src/sample_py_service/api/routes.py`.
- Work Item 2 — Preserve line numbers and `[repo@short_sha:path#Lstart-Lend]` citations in `search_code`, `read_file`, initial retrieval context: PASS — `run_search_code()` numbers lines with `start_line` under canonical `format_citation()` headers (`tools/readonly.py:92-103`); `read_file` already emitted numbered lines and canonical citations (`tools/readonly.py:155-185`); `_format_initial_retrieval_context()` emits canonical `### [repo@sha:path#Lx-Ly]` headers with `N: ` line numbers (`agent/orchestrator.py:121-166`). `assemble_context()` now numbers lines by default (`rag/retrieval.py:251-279`).
- Work Item 2 — `build_system_prompt()` explicit about observed line numbers / no fabrication: PASS — `agent/orchestrator.py:198-215` requires using `N: ` prefixes and `[repo@sha:path#Lstart-Lend]` headers and forbids fabricating unverified line numbers or symbols; Option A / Option B JSON formats are explicit.
- Work Item 3 — Safety boundaries intact: PASS — `src/difflore/tools/mutating.py` is unmodified (`run_run_tests` allowlist unchanged); `/fix` stays proposal-only (`patch_valid` computed, no apply); `/docs` keeps doc-only + citation validation (`docs/service.py:462-475`, `docs/validator.py:48-138`); `/ask` orchestrator keeps read-only tool registry and untrusted-data wrapping; integration test asserts the `/docs` approval row stays `pending`.
- Work Item 4 — Unit and integration regression tests: PASS — `tests/unit/test_v12_pr2_live_grounding.py` (4 tests: numbered lines/assemble context, nested-brace JSON + fenced diff extraction, secret redaction + untrusted wrapping, `search_code`/orchestrator citation preservation) and `tests/integration/test_v12_pr2_services.py` (numbered views for `/fix`/`/pr`/`/docs`, overlapping chunks, braced/fenced diff validation, approval-gate preservation).
- Scope guardrails / stack compliance: PASS — No deferred surfaces, no paid-service requirement, no changes to `.env.example`; shared helpers reused by `eval/llm_eval.py` without altering PR 1 behavior (offline suite passes).

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `139 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `164 passed, 1 skipped, 3 warnings in 43.36s` (exit 0; includes the 5 new PR 2 tests)
- Secret scan across `tests/unit/test_v12_pr2_live_grounding.py`, `tests/integration/test_v12_pr2_services.py`, and `.agents/conversations/v1.2-PR2-live-grounding-upgrades/` -> only test placeholder `token="ghp_test"` (`tests/integration/test_v12_pr2_services.py:342`); `git diff .env.example` -> empty.
- `git status --short` -> 11 modified tracked files plus untracked `.agents/conversations/v1.2-PR2-live-grounding-upgrades/`, `tests/unit/test_v12_pr2_live_grounding.py`, `tests/integration/test_v12_pr2_services.py`; branch remains `feat/v1.2-pr1-eval-harness-accuracy` (see Finding 5).
- `.venv/bin/python` snippet calling `extract_unified_diff()` on a plain diff with a `+    return {"diff": "new"}` line -> returns `'old'` (see Finding 1).

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/fix/patcher.py:28-52

`extract_unified_diff()` scans for any valid JSON object before it checks for fenced diff blocks or a `--- ` diff header. When a service passes an already-extracted plain diff to it (`fix/service.py:325`, `pr/service.py:285`, `docs/service.py:444`), a diff line that is itself a valid JSON object containing a `"diff"`, `"patch"`, or `"unified_diff"` string key is mistaken for the JSON wrapper and the whole diff is replaced by that string.

Expected:
- Prefer an existing unified-diff structure (text starting with `--- ` or a fenced diff block) before scanning arbitrary `{...}` objects, so valid diffs that contain JSON/dict literals are not corrupted.

Evidence:
- `src/difflore/fix/patcher.py:35-45` scans every `{` and returns `extract_unified_diff(val)` for keys `("unified_diff", "diff", "patch")` before the fence/`--- ` checks at lines 47-52.
- Reproduced with a plain diff: `extract_unified_diff('--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n def f():\n-    return {"diff": "old"}\n+    return {"diff": "new"}\n')` returns `'old'`.

## Finding 2

Severity: Minor
Status: Open
Location: src/difflore/agent/orchestrator.py:102-110

`build_numbered_file_views()` places the `OBSERVATION [repo@sha:path#L1-LN]:` header outside the `<untrusted_repository_data>` wrapper. The header embeds the repository-supplied `rel_path` without newline/control-character sanitization, and `/fix`, `/pr`, and `/docs` insert this output directly into the user prompt without wrapping the whole views section. A repository path containing a newline could place attacker-controlled text in trusted prompt space.

Expected:
- Repository paths in headers are sanitized (e.g. strip/replace newlines and control characters) or the header is included inside the untrusted wrapper, per AGENTS.md §6 (treat repository contents as untrusted data).

Evidence:
- `src/difflore/agent/orchestrator.py:102-103`: `header = f"OBSERVATION [{repo_full_name}@{short_sha}:{rel_path}#L1-L{total_lines}]:"` followed by `block = f"{header}\n{wrap_untrusted_data(rel_path, numbered)}"`; only the body is wrapped.
- `src/difflore/fix/service.py:296-303`, `src/difflore/pr/service.py:240-241`, `src/difflore/docs/service.py:390-395` append the raw `numbered_views` section into the user prompt.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/agent/orchestrator.py:102-110, src/difflore/agent/orchestrator.py:121-166, src/difflore/rag/retrieval.py:426

`build_numbered_file_views()` truncates the numbered body with `numbered[:remaining]` and can cut a line mid-text, while the header still advertises `#L1-L{total_lines}` for the complete file. Separately, `_format_initial_retrieval_context()` re-implements budget/format logic that differs in header length from `assemble_context()`, so near the char budget the displayed initial context and `state.retrieved_context` (from `assembled.citations`) can disagree on which chunks were included. `_retrieval_cache_key()` also hard-codes `"numbered": True` instead of deriving it from the formatting option.

Expected:
- Truncated views show only actually-visible line ranges or a clearly marked cut line, and header ranges do not claim unviewed lines.
- One shared context formatter keeps displayed context and attached citations consistent, and the cache key reflects the actual `include_line_numbers` value.

Evidence:
- `src/difflore/agent/orchestrator.py:102-110`: `remaining = max(120, char_budget - len(header) - 100)`, `trimmed = numbered[:remaining].rstrip()`, header range remains `#L1-L{total_lines}`.
- `src/difflore/agent/orchestrator.py:145` uses `### [cite] (...)` headers while `src/difflore/rag/retrieval.py:264-275` uses `[repo@commit] path:start-end (...)` plus code fences, giving different budget consumption.
- `src/difflore/rag/retrieval.py:426`: `"numbered": True` is constant although `assemble_context(..., include_line_numbers=...)` exists (`rag/retrieval.py:255`).

## Finding 4

Severity: Nit
Status: Open
Location: src/difflore/fix/service.py:25, src/difflore/pr/service.py:34, src/difflore/docs/service.py:25, src/difflore/agent/orchestrator.py:82

Shared helpers live in domain-specific modules and are imported across domains: `build_numbered_file_views()` sits in `agent/orchestrator.py` and is imported by `docs/`, `fix/`, and `pr/` services, while `load_branch_files()` sits in `docs/discovery.py` and is imported by `fix/` and `pr/`. `wrap_untrusted_data` import from orchestrator is pre-existing style, but the new `load_branch_files` edge is new.

Expected:
- Shared formatting/reconstruction helpers live in a neutral shared module to avoid cross-domain coupling inside `src/difflore/`.

Evidence:
- `src/difflore/fix/service.py:21,25`, `src/difflore/pr/service.py:21,34`, `src/difflore/docs/service.py:25,32`.

## Finding 5

Severity: Nit
Status: Open
Location: (working tree)

All PR 2 changes are still uncommitted in the working tree on branch `feat/v1.2-pr1-eval-harness-accuracy`, and the two new test files are untracked. This is disclosed in `implementation.md`, but the changes and tests would be missed by a commit made from tracked files only. The working tree also contains an unrelated untracked directory `gnome-ext-hanabi/`.

Expected:
- Before this PR is committed/merged, stage the PR 2 source changes, new tests, and `.agents/conversations/v1.2-PR2-live-grounding-upgrades/` on a dedicated branch, and keep unrelated untracked directories out of the commit.

Evidence:
- `git status --short`: `M src/difflore/...` for 11 files, `M tests/e2e/test_docs_api_e2e.py`, `?? tests/unit/test_v12_pr2_live_grounding.py`, `?? tests/integration/test_v12_pr2_services.py`, `?? gnome-ext-hanabi/`; `git branch --show-current` -> `feat/v1.2-pr1-eval-harness-accuracy`.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-31
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Port line-numbered file views and improved diff-generation prompts into `fix/`, `pr/`, `docs/`: PASS — Behavior retained from Round 1; shared `build_numbered_file_views()` and `load_branch_files()` now live in neutral `src/difflore/rag/context.py:44-159` and are imported by all three services. `extract_unified_diff()` (`src/difflore/fix/patcher.py:28-67`) now preserves raw diffs starting with `--- ` and fenced diff blocks before scanning `{...}` JSON objects, and skips JSON scanning when `--- ` precedes `{`.
- Work Item 2 — `ReadOnlyAgentOrchestrator` and tool outputs preserve exact line numbers and canonical citations: PASS — `orchestrator.py:212-232` routes initial retrieval through one shared `assemble_context(..., canonical_citations=True, redact_content=True)` call so displayed context and `state.retrieved_context` agree 1:1; `readonly.py:87-96` filters displayed `search_code` items to match `res.assembled.citations`; `build_system_prompt()` prompt rules unchanged from approved Round 1.
- Work Item 3 — Safety boundaries intact: PASS — `build_numbered_file_views()` sanitizes header labels (`rag/context.py:16-18`), puts the `OBSERVATION [...]` header inside `<untrusted_repository_data>` (`rag/context.py:70,104`), and keeps secret redaction; `tools/mutating.py` unmodified; `/fix` remains proposal-only, `/docs` doc-only with approval row pending.
- Work Item 4 — Unit and integration regression tests: PASS — `tests/unit/test_v12_pr2_live_grounding.py` adds assertions for plain diffs containing JSON literals, path newline/control-character sanitization and untrusted header wrapping, truncated header range `#L1-L{visible_end}`, cache-key differentiation by `include_line_numbers`, and tight-budget citation alignment; integration suite remains green.
- Scope guardrails / stack compliance: PASS — No deferred surfaces or paid-service requirements; `.env.example` unchanged.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `140 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `164 passed, 1 skipped, 3 warnings in 44.23s` (exit 0)
- `.venv/bin/python` snippet calling `extract_unified_diff()` on plain diff with `-    return {"diff": "old"}` / `+    return {"diff": "new"}` -> returns full diff intact; JSON-wrapped diff and fenced diff still extract cleanly (issue in Round 1 Finding 1 no longer reproduces).
- `git status --short` -> 11 modified tracked files plus untracked `.agents/conversations/v1.2-PR2-live-grounding-upgrades/`, `src/difflore/rag/context.py`, `tests/unit/test_v12_pr2_live_grounding.py`, `tests/integration/test_v12_pr2_services.py`, and unrelated `gnome-ext-hanabi/`; branch still `feat/v1.2-pr1-eval-harness-accuracy` (Finding 5 unchanged).

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `src/difflore/fix/patcher.py:35-65` returns raw `--- ` diffs immediately, checks fenced diff blocks before JSON, and only scans JSON braces when the first `{` comes before any `--- `. Independent run returned the plain diff unchanged.
- Finding 2 (from Round 1): Resolved — `src/difflore/rag/context.py:16-18` `_sanitize_header_text()` strips newlines/control characters from repo name, short SHA, and `rel_path`; `rag/context.py:70,104` place the `OBSERVATION [...]` header inside `wrap_untrusted_data(...)`. Unit test asserts the malicious newline path is flattened and the whole block is wrapped.
- Finding 3 (from Round 1): Resolved — `rag/context.py:80-105` truncates on line boundaries and rewrites header to `#L1-L{visible_end}` plus `... (truncated after line X of Y)`; `orchestrator.py:212-232` reuses `assemble_context()` instead of a duplicate formatter; `rag/retrieval.py:418-440` uses `"numbered": include_line_numbers` in the cache key. Unit test asserts the header no longer claims `#L1-L29` and the two cache keys differ.
- Finding 4 (from Round 1): Resolved — `build_numbered_file_views`, `load_branch_files`, `reconstruct_files_from_chunks`, and `wrap_untrusted_data` now reside in `src/difflore/rag/context.py`; `fix/service.py:27`, `pr/service.py:36`, `docs/service.py:36`, `docs/discovery.py:11`, `agent/orchestrator.py:13`, `rag/retrieval.py:19`, and `tools/readonly.py:17` import from it.
- Finding 5 (from Round 1): Open — working tree is still uncommitted on `feat/v1.2-pr1-eval-harness-accuracy` with untracked PR 2 files and unrelated `gnome-ext-hanabi/`. Disclosed as an environment restriction in Implementation Round 2; Nit only, not blocking.

### Findings

## Finding 5 (carried from Round 1)

Severity: Nit
Status: Open
Location: (working tree)

PR 2 changes remain uncommitted on branch `feat/v1.2-pr1-eval-harness-accuracy`; new file `src/difflore/rag/context.py` and both new test files are untracked, and unrelated `gnome-ext-hanabi/` is present.

Expected:
- Commit PR 2 on a dedicated branch, including the new `src/difflore/rag/context.py` and new test files, and leave `gnome-ext-hanabi/` out of the commit.

Evidence:
- `git status --short` and `git branch --show-current` output above; Implementation Round 2 notes `.git/refs/heads/` is read-only in the sandbox.
