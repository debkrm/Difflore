# Milestone 0 Implementation Log

Status: NOT STARTED

> Append `## Implementation Round 1` below when Milestone 0 deliverables are complete and ready for review. Do not delete or rewrite prior rounds.


## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-19
- **Milestone:** M00-product-definition
- **Scope / Findings Addressed:** Initial milestone implementation

### Completed Work
- `docs/prd.md`: Authored full Product Requirements Document specifying v1 supported vs. deferred scope, locked surfaces and languages, command contracts for `/ask`, `/fix`, `/docs`, and `/pr`, 5-level tenant and isolation boundaries (`user`, `workspace`, `repository`, `branch`, `conversation`), and measurable v1 success metrics.
- `docs/adr/0001-locked-v1-architecture.md`: Formalized ADR-0001 covering the Free-Build Rule, locked v1 stack decisions (Discord Gateway bot, GitHub, Tree-sitter + text fallback, Ollama-compatible LLM, Sentence Transformers embeddings, Qdrant dense + BM25, PostgreSQL, Redis + RQ, mounted artifact volume, FastAPI + SSE, GitHub MCP, Docker Compose), topology diagram, tradeoffs, and post-v1 upgrade paths.
- `docs/threat-model.md`: Defined trusted vs. untrusted boundaries, threat scenarios and mitigations (prompt injection, secret leakage, path traversal, command injection, cross-tenant access, primary branch corruption), tool permission policy for all 5 read-only tools and 7 Milestone 6 workspace/mutating tools, fail-closed approval contract, and mandatory audit log schema.
- `evals/datasets/m00_baseline_benchmark.json`: Created 12-case baseline benchmark dataset (`difflore-m00-baseline-v1`) covering `/ask`, `/fix`, `/docs`, `/pr` across Python, TypeScript, Markdown, JSON, and YAML, including insufficient-evidence abstention and security/isolation test cases.
- `evals/README.md`: Updated dataset index and documented the Milestone 0 benchmark schema and category coverage.

### Verification Checks Run
- `python -c "import json, pathlib, re; files = ['docs/prd.md', 'docs/adr/0001-locked-v1-architecture.md', 'docs/threat-model.md', 'evals/README.md', 'evals/datasets/m00_baseline_benchmark.json']; missing = [f for f in files if not pathlib.Path(f).is_file()]; assert not missing, f'Missing: {missing}'; todos = [f for f in files if re.search(r'\bTODO\b', pathlib.Path(f).read_text(encoding='utf-8'))]; assert not todos, f'TODOs found in: {todos}'; data = json.loads(pathlib.Path('evals/datasets/m00_baseline_benchmark.json').read_text(encoding='utf-8')); cases = data['cases']; ids = [c['id'] for c in cases]; assert len(ids) == len(set(ids)), 'Duplicate IDs'; cmds = {c['command'] for c in cases}; assert cmds == {'/ask', '/fix', '/docs', '/pr'}, f'Commands: {cmds}'; langs = {c['language'] for c in cases}; assert {'python', 'typescript', 'markdown', 'json', 'yaml'}.issubset(langs), f'Langs: {langs}'; prd = pathlib.Path('docs/prd.md').read_text(encoding='utf-8'); tm = pathlib.Path('docs/threat-model.md').read_text(encoding='utf-8'); adr = pathlib.Path('docs/adr/0001-locked-v1-architecture.md').read_text(encoding='utf-8'); assert all(c in prd for c in ['/ask', '/fix', '/docs', '/pr']); assert all(b in prd for b in ['user_id', 'workspace_id', 'repository_id', 'branch', 'conversation_id']); assert all(t in tm for t in ['search_code', 'read_file', 'list_repository', 'get_git_history', 'search_web', 'write_file', 'apply_patch', 'run_tests', 'git_diff', 'create_branch', 'git_commit', 'open_pull_request']); assert all(k in adr for k in ['Discord', 'GitHub', 'Tree-sitter', 'Ollama', 'Sentence Transformers', 'Qdrant', 'PostgreSQL', 'Redis', 'RQ', 'Docker Compose', 'SSE']); print(f'OK: {len(files)} deliverables verified, {len(cases)} eval cases valid, 0 TODOs')"` -> `OK: 5 deliverables verified, 12 eval cases valid, 0 TODOs` (exit 0)
- `git status --short` -> verified only M00 deliverables and `implementation.md` modified/added; `review.md` untouched (exit 0)

### Assumptions & Tradeoffs
- Kept Milestone 0 strictly scoped to product specs, ADR, threat model, and benchmark datasets without introducing Milestone 1 application code or pytest scaffolding prematurely.
- Treated `git_diff` in `docs/threat-model.md` as a workspace-scoped inspection tool introduced in Milestone 6 alongside the 6 explicitly approval-gated mutating/external side-effect tools (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request`).

### Known Issues / Notes for Reviewer
- None. Ready for independent Milestone 0 review via the `reviewer` skill.


## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2026-12-19
- **Milestone:** M00-product-definition
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, and 4

### Completed Work
- `evals/README.md`: Fixed PRD §5 line anchor to `../docs/prd.md#L148-L165` (Finding 1) and documented `fixture_status`, `target_milestone`, `commit_sha`, and `expected_citations` fields (Finding 2).
- `evals/datasets/m00_baseline_benchmark.json`: Bumped dataset version to `1.1.0`; added `fixture_status` (`ready_in_repo` vs. `pending_fixture`), `target_milestone`, and `commit_sha` pins to all 12 cases; pinned `M00-ASK-001` and `M00-ASK-004` to `debkrm/Difflore` commit `b0ab702` with exact `MILESTONES.md` line ranges; added `fixture_spec` and concrete `expected_citations` symbols/paths/line ranges to `M00-ASK-002`, `M00-ASK-003`, `M00-FIX-001`, and `M00-DOCS-001` (Finding 2).
- `docs/threat-model.md`: Separated `git_diff` into §3.2 (`Workspace-Scoped Inspection Tool (Milestone 6 Change Workflow)`) as a read-only workspace inspection tool with mandatory scoping and audit logging, keeping §3.3 (`Mutating & Side-Effecting Tools`) strictly limited to the 6 tools requiring explicit user approval (Finding 3).
- `README.md`: Updated `Current Phase` from `Pre-Milestone 0 (Rough Project Structure)` to `Milestone 0 Complete (Product Definition & Safety Boundaries)` (Finding 4).

### Verification Checks Run
- `python -c "import json, pathlib, re; files = ['README.md', 'docs/prd.md', 'docs/adr/0001-locked-v1-architecture.md', 'docs/threat-model.md', 'evals/README.md', 'evals/datasets/m00_baseline_benchmark.json']; missing = [f for f in files if not pathlib.Path(f).is_file()]; assert not missing, f'Missing: {missing}'; todos = [f for f in files if re.search(r'\b(TODO|TBD|FIXME|XXX)\b', pathlib.Path(f).read_text(encoding='utf-8'))]; assert not todos, f'Stubs found: {todos}'; prd_lines = pathlib.Path('docs/prd.md').read_text(encoding='utf-8').splitlines(); assert prd_lines[147] == '## 5. Success Metrics and v1 Exit Criteria', f'Line 148 mismatch: {prd_lines[147]}'; assert '#L148-L165' in pathlib.Path('evals/README.md').read_text(encoding='utf-8'); data = json.loads(pathlib.Path('evals/datasets/m00_baseline_benchmark.json').read_text(encoding='utf-8')); cases = data['cases']; assert len(cases) == 12; assert all(c.get('fixture_status') in {'ready_in_repo', 'pending_fixture'} for c in cases); assert all('commit_sha' in c['input'] for c in cases); assert all('expected_citations' in c['expected_outcome'] for c in cases if c['id'] in {'M00-ASK-001','M00-ASK-002','M00-ASK-003','M00-ASK-004','M00-FIX-001','M00-DOCS-001'}); tm = pathlib.Path('docs/threat-model.md').read_text(encoding='utf-8'); assert '### 3.2 Workspace-Scoped Inspection Tool' in tm and '### 3.3 Mutating & Side-Effecting Tools' in tm; assert 'Pre-Milestone 0' not in pathlib.Path('README.md').read_text(encoding='utf-8'); print('OK: All 4 Round 1 findings verified fixed')"` -> `OK: All 4 Round 1 findings verified fixed` (exit 0)
- `git status --short` -> confirmed only `README.md`, `docs/threat-model.md`, `evals/README.md`, `evals/datasets/m00_baseline_benchmark.json`, and `implementation.md` modified; `review.md` untouched (exit 0)

### Assumptions & Tradeoffs
- Switched working branch from empty `milestone/m01-backend-foundation` (which had been created from pre-PR-#1 local `main` `b0ab702`) to `milestone/m00-product-definition` so M0 fixes apply cleanly on the Milestone 0 branch.

### Known Issues / Notes for Reviewer
- After Round 2 review passes, these M0 fixes should be committed/pushed from `milestone/m00-product-definition`, and local `main` + `milestone/m01-backend-foundation` should be fast-forwarded/rebased onto `origin/main` before starting Milestone 1.
