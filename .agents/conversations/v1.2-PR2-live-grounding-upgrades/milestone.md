# v1.2 PR 2 — Live Product `/fix`, `/pr`, `/docs` & `/ask` Grounding Upgrades (`v1.2_roadmap.md` §3)

## Goal
Apply the proven `dev` improvements from PR 1 to Difflore's production services (`src/difflore/`).

## Work Items
1. **Port line-numbered file views and improved diff-generation prompts into `src/difflore/fix/`, `src/difflore/pr/`, and `src/difflore/docs/`**
   - Provide 1-indexed `N: ` line-numbered file/context views and explicit `@@` hunk instructions (without copying `N: ` prefixes into diff lines).
   - Handle JSON responses containing code/diffs with nested braces and fenced diff blocks cleanly.
   - Fix chunk reconstruction in `PrService` so overlapping chunks do not distort line numbers during diff validation.
2. **Ensure `ReadOnlyAgentOrchestrator` (`src/difflore/agent/orchestrator.py`) and tool outputs preserve exact line numbers cleanly for grounded `[repo@sha:path#Lx-Ly]` citations**
   - Preserve 1-indexed / `start_line`-indexed `N: ` line numbers and canonical `[repo@short_sha:path#Lstart-Lend]` headers in `search_code`, `read_file`, and initial retrieval context.
   - Keep `build_system_prompt()` explicit about using observed line numbers for `[repo@sha:path#Lx-Ly]` citations and not fabricating unverified line numbers or symbols.
3. **Preserve all safety boundaries (`AGENTS.md` §5–6)**
   - Keep all approval gates, allowlisted `run_tests` (`run_run_tests`), proposal-only `/fix` behavior, doc-only `/docs` validation, and read-only `/ask` defaults intact.
4. **Add/update unit and integration regression tests**
   - Verify improved patch validity (including overlapping chunks and diffs with braces), line-numbered views, and `[repo@sha:path#Lx-Ly]` citation formatting.

## Verification Commands
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/pytest -q`
