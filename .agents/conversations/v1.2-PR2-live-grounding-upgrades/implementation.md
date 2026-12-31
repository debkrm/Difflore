## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-31
- **Milestone:** v1.2-PR2-live-grounding-upgrades
- **Scope / Findings Addressed:** Initial v1.2 PR 2 implementation (`v1.2_roadmap.md` §3 — Live Product `/fix`, `/pr`, `/docs` & `/ask` Grounding Upgrades)

### Completed Work
- `.agents/conversations/v1.2-PR2-live-grounding-upgrades/milestone.md`: Created PR 2 milestone contract from `v1.2_roadmap.md` §3.
- `src/difflore/agent/llm.py`: Added `extract_json_dict()` (using `json.JSONDecoder().raw_decode()` so nested `{...}` braces inside code/diffs parse reliably) and `supports_json_mode()`.
- `src/difflore/fix/patcher.py`: Added `extract_unified_diff()` to extract unified diffs cleanly from JSON objects, fenced diff blocks, or raw diff output.
- `src/difflore/rag/retrieval.py`: Added `format_numbered_lines()`, updated `assemble_context()` to include `start_line`-indexed `N: ` line numbers by default (`include_line_numbers: bool = True`), and included `"numbered": True` in `RetrievalService._retrieval_cache_key()`.
- `src/difflore/eval/llm_eval.py`: Reused shared `supports_json_mode`, `extract_unified_diff`, and `format_numbered_lines` helpers without altering eval behavior.
- `src/difflore/tools/readonly.py`: Updated `run_search_code()` to format returned chunks with `start_line`-indexed `N: ` line numbers matching their `### [repo@short_sha:path#Lstart-Lend]` citation headers.
- `src/difflore/agent/orchestrator.py`:
  - Updated `build_system_prompt()` to instruct the agent to use `N: ` line-number prefixes and `[repo@short_sha:path#Lstart-Lend]` headers for grounded citations and clarified Option A / Option B JSON response format.
  - Added `_format_initial_retrieval_context()` so `ReadOnlyAgentOrchestrator.run()` formats seeded chunks with `[repo@short_sha:path#Lstart-Lend]` headers and `N: ` line numbers (falling back to `assembled.context_text` for lightweight test mocks).
  - Updated `_extract_json_action()` to delegate to `extract_json_dict()` and added `build_numbered_file_views()` for bounded, secret-redacted, `<untrusted_repository_data>`-wrapped 1-indexed file observations.
- `src/difflore/docs/discovery.py`: Added `load_branch_files()` to reconstruct branch files via `reconstruct_files_from_chunks()` and overlay stored file snapshots when available.
- `src/difflore/fix/service.py`: Ported 1-indexed `File Views` (`build_numbered_file_views()`), updated proposal-only system/user prompts with `N: ` unified-diff hunk and `[repo@short_sha:path#Lstart-Lend]` citation instructions, enabled `json_mode=True` when supported, and used `extract_json_dict()` + `extract_unified_diff()` + `load_branch_files()`.
- `src/difflore/pr/service.py`: Moved `CodeChunk` reconstruction before LLM generation via `load_branch_files()` (fixing overlapping-chunk line-number misalignment), added 1-indexed `File Views`, updated system/user prompts with `N: ` unified-diff hunk instructions, enabled `json_mode=True` when supported, and updated `_parse_pr_json()` to use `extract_json_dict()` + `extract_unified_diff()`.
- `src/difflore/docs/service.py`: Added bounded 1-indexed `Target Documentation File` view (`build_numbered_file_views()`) after `Retrieved Context`, updated system prompt for line-grounded citations and `unified_diff` `@@` hunks, enabled `json_mode=True` when supported (`max_tokens=800`), and reused `load_branch_files()`, `extract_json_dict()`, and `extract_unified_diff()`.
- `tests/e2e/test_docs_api_e2e.py`: Updated canned `pr_code_diff` hunk header from `@@ -1,4 +1,4 @@` to the true file line `@@ -10,4 +10,4 @@` in `sample_py_service/src/sample_py_service/api/routes.py` now that `PrService` aligns chunk line numbers accurately.
- `tests/unit/test_v12_pr2_live_grounding.py`: Added unit tests covering `format_numbered_lines()`, `assemble_context()`, `extract_json_dict()` / `extract_unified_diff()` with nested braces, `build_numbered_file_views()`, `run_search_code()`, and `ReadOnlyAgentOrchestrator` citation/line-number preservation.
- `tests/integration/test_v12_pr2_services.py`: Added integration regression tests verifying line-numbered file views, overlapping-chunk reconstruction, braced diff parsing/validation, and preserved approval/proposal gates across `FixService`, `PrService`, and `DocsService`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `139 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `164 passed, 1 skipped, 3 warnings in 51.62s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev >/dev/null` -> exit 0
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0

### Assumptions & Tradeoffs
- Creating a new git branch inside the sandbox failed because `.git/refs/heads/` is read-only under sandbox restrictions, so work remains uncommitted in the current working tree on `feat/v1.2-pr1-eval-harness-accuracy` for review/branching outside the sandbox.
- `assemble_context()` defaults `include_line_numbers=True` so `/ask`, `/fix`, `/pr`, `/docs`, and retrieval API callers all receive line-numbered chunks consistently while keeping the `[repo@commit] path:start-end (symbol, type)` header intact.
- All verification ran offline (`DeterministicLLMAdapter`, `FakeRedis`, in-memory `QdrantClient`, SQLite test DB, mocked `GitHubClient`); live hosted LLM and Docker/GitHub integration runs belong to PR 4 per `v1.2_roadmap.md`.

### Known Issues / Notes for Reviewer
- None.

## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-31
- **Milestone:** v1.2-PR2-live-grounding-upgrades
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, and 4 (and documents Finding 5 git-tree state)

### Completed Work
- `src/difflore/fix/patcher.py`:
  - **Finding 1:** Updated `extract_unified_diff()` to preserve already-extracted raw unified diffs (`startswith("--- ")`) and explicit fenced diff blocks before scanning `{...}` JSON objects, and skipped JSON scanning when `--- ` precedes `{`, preventing plain diffs containing `{"diff": ...}` literals from being corrupted.
- `src/difflore/rag/context.py`:
  - **Findings 2, 3, 4:** Created a neutral shared repository context module housing `wrap_untrusted_data()`, `format_numbered_lines()`, `build_numbered_file_views()`, `reconstruct_files_from_chunks()`, and `load_branch_files()`.
  - **Finding 2:** Sanitized newlines and ASCII control characters in header labels (`_sanitize_header_text()`) and wrapped the `OBSERVATION [...]` header inside `wrap_untrusted_data(...)`.
  - **Finding 3:** Updated `build_numbered_file_views()` truncation to break cleanly on line boundaries and rewrite the header range to `#L1-L{visible_end}` matching only the visible lines.
- `src/difflore/rag/retrieval.py`:
  - **Finding 3:** Unified canonical chunk formatting inside `assemble_context(..., canonical_citations=..., redact_content=...)` so displayed context and attached citations share one budget loop; updated `RetrievalService.search(..., include_line_numbers=True)` and `_retrieval_cache_key()` so `"numbered"` reflects the actual `include_line_numbers` value.
  - **Finding 4:** Re-exported `format_numbered_lines` from `difflore.rag.context`.
- `src/difflore/agent/orchestrator.py`:
  - **Finding 3:** Removed `_format_initial_retrieval_context()` and routed initial retrieval seeding through `assemble_context(..., canonical_citations=True, redact_content=True)` so `state.retrieved_context` and displayed `Initial Grounded Context:` agree 1:1 on included chunks.
  - **Finding 4:** Re-exported `wrap_untrusted_data` from `difflore.rag.context`.
- `src/difflore/tools/readonly.py`:
  - **Finding 3:** Filtered `run_search_code()` displayed chunks to match `res.assembled.citations` when citations are present so output and citations stay aligned.
- `src/difflore/docs/discovery.py`, `src/difflore/fix/service.py`, `src/difflore/pr/service.py`, `src/difflore/docs/service.py`:
  - **Finding 4:** Updated imports to consume `build_numbered_file_views`, `load_branch_files`, `reconstruct_files_from_chunks`, and `wrap_untrusted_data` from the neutral `difflore.rag.context` module.
- `tests/unit/test_v12_pr2_live_grounding.py`:
  - **Findings 1–3:** Added regression assertions covering plain diffs with `{"diff": ...}` literals, newline/control-character sanitization and header wrapping inside `<untrusted_repository_data>`, line-boundary truncation with `#L1-L{visible_end}` header adjustment, `include_line_numbers` cache-key differentiation, and tight-budget citation alignment in `ReadOnlyAgentOrchestrator`.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `140 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `164 passed, 1 skipped, 3 warnings in 49.74s` (exit 0)
- `.venv/bin/python scripts/run_llm_eval.py --provider offline --split dev >/dev/null` -> exit 0
- `.venv/bin/python scripts/run_pr4_llm_eval.py --offline --split all >/dev/null` -> exit 0
- `.venv/bin/python -c '...extract_unified_diff(d)...'` -> `DIFF_LITERAL_OK` (exit 0)

### Assumptions & Tradeoffs
- **Finding 5:** `.git/refs/heads/` is read-only inside the command sandbox, so PR 2 changes remain uncommitted on `feat/v1.2-pr1-eval-harness-accuracy`; when staging/committing outside the sandbox on a dedicated PR 2 branch, exclude the unrelated untracked `gnome-ext-hanabi/` directory.

### Known Issues / Notes for Reviewer
- None.
