# Review — Milestone 7

## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — API route and schema discovery: FAIL — single-file FastAPI/JS route and schema discovery works and is unit-tested, but router mount prefixes (`include_router`) are not resolved, so discovered paths omit prefixes such as `/api/v1` (Finding 3).
- Work item — Link implementation symbols, tests, and existing documentation: PASS — `SymbolLink.test_refs`/`doc_refs` link implementation chunks to test and doc files; unit test asserts `list_items` links to `tests/test_routes.py`.
- Work item — Detect stale or missing README/API documentation sections: PASS (with Minor Finding 9) — missing routes, stale routes, missing schemas, missing README, and missing README/API/Testing sections are detected; Markdown table rows are not parsed for stale routes.
- Work item — Generate documentation proposals with source citations: FAIL — proposal creation, artifact writes, and citation response work, but the validation input built from joined chunks drops blank lines and duplicates nested symbols, so valid README hunks fail validation (Finding 2). Citation enforcement also accepts non-existent paths (Finding 6).
- Work item — Add documentation-specific style and formatting checks: PASS — `validate_docs_diff` checks doc-only scope, Markdown headings, empty links, unbalanced fences, trailing whitespace, blank-line runs, relative links, and citation hints; unit tests cover the main rules.
- Work item — Reuse the safe patch, test, branch, and PR workflow from Milestone 6: FAIL (with Finding 1) — `DocsService.propose_docs` stores a pending `ActionApproval` and `/api/v1/docs/{proposal_id}/approve` reuses `PrService.approve_and_execute`; tests confirm audit events, pre/post tests, PR creation, and untouched base branch. However, the doc-only scope check lets source files named `api.py`, `usage.py`, or `readme.py` pass (Finding 1).
- Deliverable — `/docs` command for a defined documentation task: PASS (offline) — Discord `/docs` slash command (`target`, `instructions`, `repository`, `branch`) and `POST /api/v1/docs/propose` exist; e2e test sends `/docs` through the bot. Live Discord Gateway and live GitHub were not exercised.
- Deliverable — README/API documentation patch generation: FAIL — works for the tiny README in tests, but valid hunks against later sections of this repository's real `README.md` are rejected (Finding 2).
- Deliverable — Documentation validation checks: PASS — `validate_docs_diff` and `DocsValidationResult` are implemented and tested.
- Exit criterion — Generated docs match the current API behavior in the benchmark repository: FAIL — no docs benchmark fixture or test uses a repository with API routes/schemas; the integration/e2e "benchmark" repos contain only a plain class/function and a scripted diff, and `M00-DOCS-001` remains `pending_fixture` (Finding 4). Discovery also reports wrong route paths when prefixes are mounted (Finding 3).
- Exit criterion — Documentation changes are reviewable and delivered through a normal PR: PASS (offline) — proposal diff/artifacts/approval gate are returned; approval runs the M6 pipeline with mocked GitHub API; `main` SHA unchanged in integration and e2e tests.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces added; local adapters remain default; no secrets committed; tests use fake tokens only.
- CI readiness (format check enforced by `.github/workflows/ci.yml:22-26`): FAIL — `ruff format --check src tests` fails on 6 M7 files (Finding 5).

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `6 files would be reformatted, 96 files already formatted` (exit 1); files: `src/difflore/docs/discovery.py`, `src/difflore/docs/service.py`, `src/difflore/docs/validator.py`, `tests/e2e/test_docs_api_e2e.py`, `tests/integration/test_docs_service.py`, `tests/unit/test_docs_discovery_and_validator.py`
- `.venv/bin/pytest -q` -> `88 passed, 1 skipped, 2 warnings in 9.24s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py`
- `.venv/bin/pytest tests/unit/test_docs_discovery_and_validator.py tests/integration/test_docs_service.py tests/e2e/test_docs_api_e2e.py -v` -> `6 passed, 2 warnings in 2.62s` (exit 0)
- `docker compose config -q` -> exit 0
- `git status --short` -> modified `src/difflore/api/deps.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/schemas.py`, `src/difflore/bot/discord_bot.py`; untracked `src/difflore/docs/`, `src/difflore/api/routes/v1/docs.py`, `.agents/conversations/M07-docs-generation/`, and the 3 new test files; no temporary files left by this review
- Inline Python check of `is_doc_file` and `validate_docs_diff`:
  - `is_doc_file` -> `api.py True`, `src/api.py True`, `usage.py True`, `api_keys.py True`, `readme.py True`, `README.md True`, `docs/api.md True`
  - diff modifying `app/api.py` with `require_citations=True` -> `api.py diff valid: True [] []`
  - new-file diff `+++ b/docs/api.md` -> `valid: False ["Target file 'docs/api.md' not found in repository or indexed branch for validation"]`
- Inline Python check rebuilding file text from `chunk_file` output with `"\n".join`:
  - `README.md`: `chunks= 10 exact_match= False orig_lines= 173 joined_lines= 164` (9 blank lines dropped between sections)
  - `src/difflore/docs/service.py`: `exact_match= False orig_lines= 332 joined_lines= 530` (class and method chunks duplicated)
  - Real README hunk at line 126 (`## Local Development & Testing`) validated against reconstructed text -> `valid= False ["Hunk context mismatch in 'README.md' near line 126"]`
- Inline Python check of `discover_repository_docs` on this repository's route files:
  - discovered `POST /docs/propose -> /docs/propose`, `POST /pr/propose -> /pr/propose` (no `/api/v1` prefix)
  - `missing_routes: ['GET /conversations/{conversation_id}/messages', 'POST /docs/propose', ...]`
- Inline Python check of the M00-DOCS-001 fixture shape (`APIRouter(prefix="/v1")` + README endpoint table `| GET | /v1/jobs |`):
  - routes: `[('GET', '/v1/jobs/{job_id}', 'get_job', 'JobResponse')]`
  - `missing_routes: ['GET /v1/jobs/{job_id}']`, `stale_routes: []` (table row not parsed)
- Inline Python check of citation grounding:
  - README diff adding `` `does/not/exist.py#L99` `` with `indexed_files={"README.md": ..., "real.py": ...}`, `require_citations=True` -> `valid: True errors: [] warnings: []`

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/docs/discovery.py:39, 151-157; src/difflore/docs/validator.py:60-64

`is_doc_file` treats any filename whose lowercased basename starts with `readme`, `changelog`, `contributing`, `usage`, or `api` as documentation, regardless of extension. As a result, Python/JS source files such as `api.py`, `src/api.py`, `api_keys.py`, `usage.py`, and `readme.py` pass the `/docs` doc-only scope check. `validate_docs_diff` therefore accepts a documentation proposal that edits application code, which defeats the claimed restriction in `implementation.md` and the AGENTS §6 safety boundary for `/docs` changes.

Expected:
- Restrict documentation-file detection to documentation extensions (`.md`, `.mdx`, `.rst`, `.txt`, etc.) and/or extension-qualified doc basenames (e.g. `README.md`), never arbitrary `api*.py` source files.
- Add a unit test asserting a diff to `api.py`/`src/api.py` is rejected with the doc-only error.

Evidence:
- `discovery.py:39`: `_DOC_BASENAME_PREFIXES = ("readme", "changelog", "contributing", "usage", "api")`; `:157`: `return any(lower_name.startswith(prefix) for prefix in _DOC_BASENAME_PREFIXES)`.
- Inline run: `api.py -> True`, `src/api.py -> True`, `usage.py -> True`, `api_keys.py -> True`, `readme.py -> True`.
- Inline run: diff for `app/api.py` with `require_citations=True` -> `api.py diff valid: True [] []`.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/docs/service.py:211-224; src/difflore/docs/discovery.py:288-291; src/difflore/rag/chunker.py (Markdown section chunks)

`DocsService.propose_docs` builds `indexed_files` by joining `CodeChunk.content` with `"\n"`. Markdown chunker output excludes the blank lines between sections, so the reconstructed text is shorter than the real file. Python chunker output includes parent class chunks that contain method bodies and separate method child chunks, so reconstructed source files are longer than the real file. `validate_docs_diff` passes this reconstructed text to `validate_unified_diff`, which enforces exact hunk context. A correct unified diff generated against the real file therefore fails validation whenever its context falls after a dropped blank line (or inside duplicated class/method content). For this repository's `README.md`, every section after the first few lines is affected, so `/docs` cannot produce proposals for real README updates.

Expected:
- Validate hunks against the exact pinned file contents (for example, read the indexed file from the branch workspace or persist full file text/line-accurate reconstruction rather than concatenating chunks).
- Add a test with a multi-section README whose diff targets a later section and confirms validation passes.

Evidence:
- `service.py:213-219`: `indexed_files = {fp: "\n".join(c.content for c in chunks) for fp, chunks in file_chunks.items()}`; `discovery.py:291`: `file_contents[fp] = "\n".join(c.content for c in ordered)`.
- Inline run: `README.md chunks= 10 exact_match= False orig_lines= 173 joined_lines= 164`; nine blank lines missing.
- Inline run: real README hunk at line 126 (`## Local Development & Testing`) -> `valid= False ["Hunk context mismatch in 'README.md' near line 126"]`.
- Inline run: `src/difflore/docs/service.py` `exact_match= False orig_lines= 332 joined_lines= 530`.

## Finding 3

Severity: Major
Status: Open
Location: src/difflore/docs/discovery.py:11-13, 202-230

API route discovery uses `_ROUTER_PREFIX_RE` to find only the first `APIRouter(prefix=...)` string inside each file. It does not resolve `include_router(...)` mounting or an application-level prefix. For repositories that mount sub-routers (including Difflore itself, where `v1_router = APIRouter(prefix="/api/v1")` in `router.py` mounts `docs.router`, `pr.router`, etc.), discovered routes omit the mount prefix: `/docs/propose` instead of `/api/v1/docs/propose`. Documentation generated from this discovery will not match the actual API paths, and documented paths in the real prefix format are treated as missing/stale.

Expected:
- Compose router prefixes across `include_router(..., prefix=...)` mounts and/or application-level prefixes (at least for the FastAPI app's mounted v1 router) so discovered `full_path` values match the real API routes.
- Add a unit/integration test with a router mounted under a prefix from another file and assert the discovered `full_path`.

Evidence:
- `discovery.py:204-205`: `prefix_match = _ROUTER_PREFIX_RE.search(content)`; no handling of `include_router`.
- Inline run over `src/difflore/api/routes/v1/{docs,pr,ask,router}.py` produced `POST /docs/propose -> /docs/propose`, `POST /pr/propose -> /pr/propose`, and `missing_routes` containing `POST /docs/propose`, `GET /pr/{proposal_id}` even though the real paths are under `/api/v1`.

## Finding 4

Severity: Major
Status: Open
Location: tests/integration/test_docs_service.py:36-59; tests/e2e/test_docs_api_e2e.py:56-81; evals/datasets/m00_baseline_benchmark.json:268-307

The Milestone 7 exit criterion "Generated docs match the current API behavior in the benchmark repository" is not demonstrated. Both new integration/e2e benchmark repositories define only a plain Python class/function and README; they contain no FastAPI routes or schemas, so route/schema discovery is not exercised in the end-to-end flow. The LLM output is a canned diff keyed by `DeterministicLLMAdapter`, and no assertion checks that generated documentation content matches discovered routes/schemas. The M00 benchmark case `M00-DOCS-001` (target milestone `M07`) remains `"fixture_status": "pending_fixture"`, and no docs fixture repository or benchmark test was added.

Expected:
- Add a docs benchmark fixture repository with real FastAPI routes and schemas (and a README with drift, per `M00-DOCS-001`), run `/docs` end-to-end against it, and assert the proposal/discovery matches the actual routes and schemas (including the missing/stale route and schema sets).
- Verify the generated diff updates the README endpoint table to match the discovered API routes, and that the fixture status is no longer pending.

Evidence:
- `tests/integration/test_docs_service.py:40-56`: fixture writes `app.py` with `class ItemResponse` and `def get_items`, `test_app.py`, and a 3-line `README.md`; no `APIRouter` or route decorators.
- `tests/e2e/test_docs_api_e2e.py:60-77`: fixture writes `service.py` (`ping`), `test_service.py`, and `README.md`; no API routes.
- `evals/datasets/m00_baseline_benchmark.json:272-276`: `"fixture_status": "pending_fixture"`, `"fixture_spec": "Create docs-drift fixture ... README.md endpoint table omits GET /v1/jobs/{job_id} defined in src/sample_py_service/api/routes.py."`
- `ls evals/datasets/`: only `m00_baseline_benchmark.json`, `m03_retrieval_benchmark.json`, `m05_bug_logs.json`, `m05_bug_logs_holdout.json`; no docs fixture or dataset.

## Finding 5

Severity: Major
Status: Open
Location: src/difflore/docs/discovery.py:27-29, 302-304; src/difflore/docs/service.py:238-239; src/difflore/docs/validator.py:61-62; tests/e2e/test_docs_api_e2e.py:69-70, 123-125; tests/integration/test_docs_service.py:43-44, 282-284; tests/unit/test_docs_discovery_and_validator.py:46-47, 66-67, 118-120

`ruff format --check src tests` fails on six M7 files. The project CI workflow runs this check on every push/PR (`ci.yml:25-26`), so the M7 branch fails the required CI gate. The implementation handoff only reported `ruff check`, not `ruff format --check`.

Expected:
- Format the new/modified M7 files with `ruff format` and confirm `ruff format --check src tests` passes (exit 0), consistent with Milestone 1 "Automated CI checks pass on pull requests and pushes".
- Run both `ruff check src tests` and `ruff format --check src tests` during implementation verification.

Evidence:
- `.venv/bin/ruff format --check src tests` output: `6 files would be reformatted, 96 files already formatted` (exit 1), listing `src/difflore/docs/discovery.py:28:31`, `src/difflore/docs/service.py:239:23`, `src/difflore/docs/validator.py:62:27`, and lines in the three new test files.
- `.github/workflows/ci.yml:25-26`: `ruff format --check src tests`.
- `.agents/conversations/M07-docs-generation/implementation.md` Verification Checks Run lists only `.venv/bin/ruff check src tests`.

## Finding 6

Severity: Minor
Status: Open
Location: src/difflore/docs/validator.py:16-20, 116-124

The `require_citations=True` check only tests whether added documentation lines match a regex for any filename with a known extension or the words `Source(s):`/`References:`. It does not verify that the cited file path exists in `indexed_files` or that the line range is valid. A hallucinated citation such as `` `does/not/exist.py#L99` `` passes validation with no error or warning, so the grounding requirement ("source citations", PRD §5 "100% of cited file paths ... exist") is not enforced.

Expected:
- Parse cited file paths/line references from added lines and reject (or warn) when a cited path is not in the indexed branch files, and when an explicit line number exceeds the file length.
- Add a unit test for a hallucinated citation path being rejected.

Evidence:
- `validator.py:16-20`: `_CITATION_HINT_RE` matches any `...\.(py|ts|tsx|js|jsx|md|json|yaml|yml)` token; `:116-124` only calls `.search(joined)`.
- Inline run with `indexed_files={"README.md": "# Demo\n", "real.py": "x=1\n"}` and added line ``Call `ghost_symbol` in `does/not/exist.py#L99` ...`` -> `hallucinated citation valid: True errors: [] warnings: []`.

## Finding 7

Severity: Minor
Status: Open
Location: src/difflore/api/routes/v1/docs.py:91-145; src/difflore/pr/service.py:672-681

The `/docs` approve and status endpoints do not check that the proposal is a documentation proposal (`action_bundle_json["kind"] == "docs"`). Because they reuse `PrService.approve_and_execute` and `PrService.get_proposal`, `POST /api/v1/docs/{pr_proposal_id}/approve` can approve/execute a `/pr` code-change proposal and `GET /api/v1/docs/{pr_proposal_id}` returns `/pr` proposals. This mixes surfaces and could bypass intent-based separation between `/docs` and `/pr`.

Expected:
- Verify the approval record belongs to a `/docs` proposal (e.g. `action_bundle_json.get("kind") == "docs"`) in the docs approve/status routes or service, and return `NotFoundError` otherwise.

Evidence:
- `src/difflore/api/routes/v1/docs.py:100`: `res = pr_service.approve_and_execute(...)`; `:141`: `record = pr_service.get_proposal(db, proposal_id, workspace_id=workspace_id)`; no kind check.
- `src/difflore/pr/service.py:678-681`: `record = db.get(ActionApproval, proposal_id); if record is None or record.workspace_id != workspace_id: raise NotFoundError(...)`.

## Finding 8

Severity: Minor
Status: Open
Location: src/difflore/docs/service.py:108-160; docs/prd.md:117-121

PRD §3.3 error contract requires: "Target symbols/routes not found in indexed commit -> fail safely with exact missing path/symbol details." `DocsService.propose_docs` accepts any `target` string without checking it against discovered paths/symbols/routes. A request with `target` set to a non-existent module/path still runs retrieval and the LLM and may return a proposal unrelated to the requested target instead of failing with missing path/symbol details.

Expected:
- Validate `target` against indexed files/symbols/routes (or discovery findings) and raise a `ValidationError`/`NotFoundError` that lists missing paths/symbols when nothing matches.

Evidence:
- `service.py:156`: `query = f"{params.target} {params.instructions or ''}".strip()`; no existence check on `params.target` before retrieval/LLM.
- `docs/prd.md:117-121`: error/fallback contract for target symbols/routes not found.

## Finding 9

Severity: Minor
Status: Open
Location: src/difflore/docs/discovery.py:40-42, 343-349

Stale-route detection only matches `METHOD /path` text (`_DOC_METHOD_PATH_RE`). The M00-DOCS-001 benchmark fixture describes a "README.md endpoint table", and common Markdown tables use `| GET | /v1/jobs |` or `| Method | Path |` rows. Those rows are not parsed, so stale routes listed in tables are not detected. In the fixture-shape inline test, a README table documenting only `GET /v1/jobs` vs. real `GET /v1/jobs/{job_id}` reported `stale_routes: []`.

Expected:
- Also parse Markdown table rows (method column + path column) and endpoint lists in tables so stale documented routes are reported.
- Add a unit test for table-format stale routes.

Evidence:
- `discovery.py:40-42`: `_DOC_METHOD_PATH_RE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+`?(/[A-Za-z0-9_./{}-]+)`?")`.
- Inline run with README table `| GET | /v1/jobs |` -> `stale_routes: []`.
- `evals/datasets/m00_baseline_benchmark.json:274`: `"fixture_spec": "Create docs-drift fixture ... README.md endpoint table omits GET /v1/jobs/{job_id} ..."`.

## Finding 10

Severity: Minor
Status: Open
Location: README.md; .env.example (no new M7 settings)

The repository README documents Milestone 5 `/fix` and Milestone 6 `/pr` endpoints and Discord commands, but has no Milestone 7 `/docs` section. The new API (`POST /api/v1/docs/propose`, `POST /api/v1/docs/{proposal_id}/approve`, `GET /api/v1/docs/{proposal_id}`) and Discord `/docs` command are not documented. `.env.example` was not changed because no new M7 setting was added; this is acceptable if no new setting is needed.

Expected:
- Add a concise README section for the `/docs` workflow, API endpoints, Discord command, approval buttons, and artifact refs, matching the Milestone 5/6 documentation style.

Evidence:
- `grep -n "docs\|/docs" README.md` returns only line 154 (the `docs/` directory in the layout tree); no `/api/v1/docs` or Discord `/docs` section.
- `.agents/conversations/M07-docs-generation/implementation.md` Completed Work lists no README change.

## Review Round 2

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — API route and schema discovery: FAIL — mount-prefix resolution works when exact file text is passed (`POST /docs/propose -> /api/v1/docs/propose` on this repository's files), and the benchmark fixture discovers `GET /v1/jobs` and `GET /v1/jobs/{job_id}`. However, route discovery on actual indexed chunks (the default incremental index path, which does not persist file snapshots) still returns unprefixed paths and misses module-level router declarations (Finding 3, open).
- Work item — Link implementation symbols, tests, and existing documentation: PASS — unchanged and covered by `test_discover_routes_schemas_links_and_table_staleness`.
- Work item — Detect stale or missing README/API documentation sections: PASS — Markdown table rows now parsed; fixture discovery reports `missing_routes: ['GET /v1/jobs/{job_id}']`, `stale_routes: ['DELETE /v1/legacy']`, `missing_schemas: ['JobStatusResponse']`.
- Work item — Generate documentation proposals with source citations: PASS — reconstruction of `README.md` is exact (194/194 lines), a hunk in the later `## Documentation Generation` section validates, and hallucinated/out-of-range citations are rejected.
- Work item — Add documentation-specific style and formatting checks: PASS — doc-only scope now rejects `api.py`/`src/api.py`; Markdown and citation checks unchanged and unit-tested.
- Work item — Reuse the safe patch, test, branch, and PR workflow from Milestone 6: PASS — M6 `PrService.approve_and_execute` path reused; integration/e2e tests pass; `/docs` endpoints return 404 for `/pr` proposal IDs.
- Deliverable — `/docs` command for a defined documentation task: PASS (offline) — Discord `/docs` and API endpoints unchanged; e2e exercises them. Live Discord Gateway and live GitHub were not exercised.
- Deliverable — README/API documentation patch generation: PASS — fixture integration/e2e tests generate and validate README endpoint-table updates and deliver the PR.
- Deliverable — Documentation validation checks: PASS — same as Round 1 plus grounded citations.
- Exit criterion — Generated docs match the current API behavior in the benchmark repository: PASS — `M00-DOCS-001` is `fixture_status: "ready"` with `evals/fixtures/sample_py_service` (routes, schemas, tests, README endpoint table drift), and integration/e2e tests assert missing/stale routes and schemas plus the updated README table in the proposal diff.
- Exit criterion — Documentation changes are reviewable and delivered through a normal PR: PASS (offline) — integration/e2e approval runs M6 pipeline, creates mocked PR, and base branch SHA is unchanged.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces, local adapters remain default, no secrets committed.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` both pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `102 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `90 passed, 1 skipped, 2 warnings in 11.07s` (exit 0); skipped test is the pre-existing live-service RQ test
- `.venv/bin/pytest tests/unit/test_docs_discovery_and_validator.py tests/integration/test_docs_service.py tests/e2e/test_docs_api_e2e.py -v` -> `8 passed, 2 warnings in 3.86s` (exit 0)
- `docker compose config -q` -> exit 0
- Inline Python checks:
  - `is_doc_file`: `api.py False`, `src/api.py False`, `usage.py False`, `api_keys.py False`, `readme.py False`, `README.md True`, `docs/api.md True`, `API.md True`, `README True`, `CHANGELOG True`
  - diff for `app/api.py` with `indexed_files={"app/api.py": "x = 1\n"}` -> `valid: False`, error `Documentation proposal may only modify documentation files, not 'app/api.py'`
  - `reconstruct_files_from_chunks` on real `chunk_file` output for `README.md`: exact match `True`, `orig: 194 rec: 194`; for `src/difflore/docs/service.py`: exact match `False` (`400/400` lines but 47 lines differ; module docstring, imports, and module-level constants are empty); same for `src/difflore/docs/discovery.py`, `src/difflore/api/routes/v1/docs.py`, `src/difflore/api/deps.py`
  - Real `README.md` hunk near line 126 validated against reconstructed README -> no hunk-context error (only citation-not-in-indexed-set error in that ad-hoc check, because only README was passed)
  - `discover_repository_docs` with exact contents of `src/difflore/api/**/*.py`: routes include `POST /docs/propose -> /api/v1/docs/propose`; `GET /info` on `v1_router` is missing from discovered routes
  - `discover_repository_docs` with only real `chunk_file` chunks for `src/difflore/api/routes/v1/{docs,router,pr}.py`: routes are `POST /docs/propose`, `POST /docs/{proposal_id}/approve`, `GET /docs/{proposal_id}`, `POST /pr/propose`, `POST /pr/{proposal_id}/approve`, `GET /pr/{proposal_id}` (all without `/api/v1`); reconstructed `router.py` has no `APIRouter` or `include_router` text
  - Citation validation: hallucinated `does/not/exist.py#L99` -> `valid: False`, error `Cited file path 'does/not/exist.py' does not exist in indexed repository`; out-of-range `real.py#L99` -> `valid: False`, error `Cited line 'real.py#L99' is outside file range (1-1)`
  - Fixture discovery on `evals/fixtures/sample_py_service`: routes `[('GET', '/v1/jobs', None), ('GET', '/v1/jobs/{job_id}', 'JobStatusResponse')]`; schemas `[('JobStatusResponse', ['job_id: str', 'status: str', 'progress: int'])]`; `missing_routes: ['GET /v1/jobs/{job_id}']`; `stale_routes: ['DELETE /v1/legacy']`; `missing_schemas: ['JobStatusResponse']`; `missing_sections: []`
  - `_validate_docs_target` on `{"routes.py", "README.md"}`: `'py'` ACCEPTED, `'md'` ACCEPTED, `'s'` REJECTED, `'routes.py'` ACCEPTED, `'GET /v1/jobs'` REJECTED
- `git status --short` -> modified `README.md`, `evals/datasets/m00_baseline_benchmark.json`, `src/difflore/api/deps.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/schemas.py`, `src/difflore/bot/discord_bot.py`, `src/difflore/rag/indexer.py`; untracked `.agents/conversations/M07-docs-generation/`, `evals/fixtures/`, `src/difflore/api/routes/v1/docs.py`, `src/difflore/docs/`, and the 3 docs test files; review wrote only `review.md`.

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `is_doc_file` (`discovery.py:162`) now allows only `.md/.mdx/.rst/.txt` and extensionless `readme/changelog/contributing/license`; inline miss (`api.py`, `src/api.py`, `usage.py`, `api_keys.py`, `readme.py`) all `False`; `app/api.py` diff rejected; unit test `test_is_doc_file_rejects_source_files_with_doc_prefixes` covers it.
- Finding 2 (from Round 1): Resolved — `reconstruct_files_from_chunks` (`discovery.py:187`) places chunks at exact line offsets; real `README.md` reconstruction is exact (194/194 lines) and a hunk in a later section validates; `RepositoryIndexer` writes per-file snapshots (`indexer.py:317`) and `DocsService` reads them (`service.py:213-220`); multi-section README unit and fixture integration tests cover it. Residual Python/chunk-only issue tracked under Finding 3 (Round 2).
- Finding 3 (from Round 1): Open — mount prefixes resolve when full file text is present (verified `/api/v1/docs/...` on this repository's route files), but the default indexed-chunk path still fails: `reconstruct_files_from_chunks` loses module-level `APIRouter(prefix=...)` and `include_router(...)` lines for Python files, and incremental indexing never writes snapshots for unchanged files (`indexer.py:262-264`), so `discover_repository_docs(chunks)` on real chunks returns `/docs/propose` and `/pr/propose` without `/api/v1`.
- Finding 4 (from Round 1): Resolved — `evals/fixtures/sample_py_service` contains routes, Pydantic schema, test, and README endpoint table; `M00-DOCS-001` now has `fixture_status: "ready"` and `fixture_path`; integration/e2e tests copy the fixture, assert discovery (`missing_routes`, `stale_routes`, `missing_schemas`) and the proposed README table diff, and complete the PR flow.
- Finding 5 (from Round 1): Resolved — `ruff format --check src tests` -> `102 files already formatted` (exit 0).
- Finding 6 (from Round 1): Resolved — `validate_docs_diff` (`validator.py:114-143`) checks cited paths against `indexed_files` and explicit line numbers/ranges against file length; inline hallucinated and out-of-range citations rejected; unit test covers both.
- Finding 7 (from Round 1): Resolved — `_ensure_docs_proposal` (`docs.py:28`) enforces `kind == "docs"` on both approve and status routes; e2e asserts 404 for `/pr` proposal IDs on both endpoints.
- Finding 8 (from Round 1): Resolved — `_validate_docs_target` (`service.py:93`) raises `NotFoundError` with `missing_target` details; integration test uses `nonexistent/module.py` and asserts the error. Residual bare-extension edge case noted as Finding 12.
- Finding 9 (from Round 1): Resolved — `_DOC_TABLE_ROUTE_RE` parses `| METHOD | /path |` rows; fixture discovery reports `stale_routes: ['DELETE /v1/legacy']`; unit test covers table staleness.
- Finding 10 (from Round 1): Resolved — `README.md` now has a `Documentation Generation & /docs Workflow (Milestone 7)` section with API commands, Discord `/docs`, approval buttons, and artifact paths.

### Findings

## Finding 3 (re-opened)

Severity: Major
Status: Open
Location: src/difflore/docs/discovery.py:187-225, 250-327, 428-460; src/difflore/rag/indexer.py:254-271; src/difflore/docs/service.py:203-222

Mount-prefix resolution only works when exact `file_contents` are supplied. Two supported paths still produce unprefixed routes:
1. `discover_repository_docs(chunks)` called with actual `chunk_file` output (no `file_contents`) loses all Python module-level lines (module docstring, imports, `APIRouter(prefix=...)`, `include_router(...)`), because the chunker emits no chunk for those lines. `reconstruct_files_from_chunks` therefore leaves them empty, so `_resolve_router_mount_prefixes` finds no prefixes and discovered routes are `/docs/propose`, `/pr/propose` instead of `/api/v1/docs/propose`, `/api/v1/pr/propose`.
2. In `DocsService.propose_docs`, snapshots are written by `RepositoryIndexer` only in the processed-file path (`indexer.py:317`). In the default `mode="incremental"`, unchanged files hit the skip branch (`indexer.py:254-271`) and never get a snapshot. Repositories indexed before M7 (no snapshots) therefore stay on the fallback reconstruction after an incremental re-index, and keep the unprefixed discovery result.

Expected:
- `reconstruct_files_from_chunks` must be line-accurate for Python too (or Python discovery must use exact file text/snapshots), so route discovery returns real API paths on the default incremental path.
- Write file snapshots on the incremental skip path as well (or during retrieval when missing), so existing indexed repositories gain exact snapshots after re-indexing.
- Add a test that runs discovery from real `chunk_file` output (no `file_contents`) for a router mounted with `include_router(prefix=...)` and asserts the prefixed `full_path`.

Evidence:
- Inline run on real `chunk_file` output of `src/difflore/api/routes/v1/{docs,router,pr}.py` -> discovered routes `POST /docs/propose`, `POST /docs/{proposal_id}/approve`, `GET /docs/{proposal_id}`, `POST /pr/propose`, `POST /pr/{proposal_id}/approve`, `GET /pr/{proposal_id}`; reconstructed `router.py` contains neither `APIRouter` nor `include_router`.
- Inline run `reconstruct_files_from_chunks` on real `chunk_file` output of `src/difflore/docs/discovery.py` -> `exact: False`, 47 of 542 lines differ (first diff line 1 is an empty line instead of the module docstring); same pattern for `service.py`, `api/routes/v1/docs.py`, and `api/deps.py`.
- `indexer.py:254-271`: the incremental unchanged-content branch ends with `skipped_count += 1; continue` and has no `self.storage.write_bytes` call; the only snapshot write is `indexer.py:317` inside the processed-file path.
- `service.py:220-222`: snapshot reads are wrapped in `except Exception: pass`, silently falling back to the non-exact chunk reconstruction.

## Finding 11

Severity: Minor
Status: Open
Location: src/difflore/docs/discovery.py:24-28, 330-351

`_PY_ROUTE_DECORATOR_RE` only matches routers named `router`, `app`, or `bp` (`@(?:router|app|bp)\.(get|post|...)`). Routes declared on another router variable, such as `@v1_router.get("/info")` in `src/difflore/api/routes/v1/router.py:19`, are not discovered even when exact file text is provided. The repository's own `GET /api/v1/info` route is therefore absent from discovery output.

Expected:
- Match decorators on any FastAPI router variable (for example `@<ident>.get|post|put|patch|delete(...)`, optionally excluding known non-route objects), or resolve the router variable from `APIRouter(...)` assignments.
- Add a unit test with a decorator on a non-`router` variable name.

Evidence:
- Inline run with exact contents of all `src/difflore/api/**/*.py` -> `GET /info` not in discovered routes (`info route discovered: []`), while `POST /docs/propose -> /api/v1/docs/propose` is discovered.
- `discovery.py:24-28`: decorator regex alternation is `router|app|bp`.

## Finding 12

Severity: Minor
Status: Open
Location: src/difflore/docs/service.py:107

`_validate_docs_target` accepts a target when any indexed file path ends with the lowercased target string (`fp.lower().endswith(lowered)`). Bare fragments such as `"py"` or `"md"` therefore pass target validation and proceed to retrieval/LLM instead of failing with missing-target details, contrary to the PRD §3.3 contract that unknown targets fail with exact missing path/symbol details.

Expected:
- Match targets by exact path, path suffix with a separator boundary (e.g. `/routes.py` or exact basename), symbol name, schema name, route path, or handler name — not by arbitrary string suffix.
- Add a test that a fragment such as `"py"` is rejected.

Evidence:
- Inline run `_validate_docs_target` with `indexed_files={"routes.py": ..., "README.md": ...}` -> `'py' ACCEPTED`, `'md' ACCEPTED`, `'s' REJECTED NotFoundError`.
- `service.py:107`: `if any(lowered == fp.lower() or fp.lower().endswith(lowered) for fp in indexed_files): return`.

## Review Round 3

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 3
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — API route and schema discovery: PASS — discovery now resolves mount prefixes from real `chunk_file` output (no `file_contents`): `src/difflore/api/routes/v1/{docs,router,pr}.py` yield `/api/v1/docs/propose`, `/api/v1/docs/{proposal_id}/approve`, `/api/v1/docs/{proposal_id}`, `/api/v1/pr/...`, and `/api/v1/info`. Router files are reconstructed exactly (`router.py` exact match `True`). `discover_repository_docs` with exact contents of `src/difflore/api/**/*.py` also returns `/api/v1/docs/...`.
- Work item — Link implementation symbols, tests, and existing documentation: PASS — unchanged and covered by unit tests.
- Work item — Detect stale or missing README/API documentation sections: PASS — fixture discovery reports `missing_routes: ['GET /v1/jobs/{job_id}']`, `stale_routes: ['DELETE /v1/legacy']`, `missing_schemas: ['JobStatusResponse']`.
- Work item — Generate documentation proposals with source citations: PASS — reconstruction, snapshot loading, and citation grounding unchanged from the verified Round 2 state.
- Work item — Add documentation-specific style and formatting checks: PASS — unchanged from Round 2.
- Work item — Reuse the safe patch, test, branch, and PR workflow from Milestone 6: PASS — M6 `PrService` path unchanged and integration/e2e tests pass.
- Deliverable — `/docs` command for a defined documentation task: PASS (offline) — discord `/docs` and `/api/v1/docs` endpoints exercised by e2e. Live Discord Gateway and live GitHub were not exercised.
- Deliverable — README/API documentation patch generation: PASS — fixture integration/e2e tests generate, validate, and deliver README updates through the PR flow.
- Deliverable — Documentation validation checks: PASS — validated in Round 2, regression checks pass.
- Exit criterion — Generated docs match the current API behavior in the benchmark repository: PASS — `M00-DOCS-001` is `ready`, fixture discovery matches its real routes/schemas, and integration/e2e assert the proposal diff and PR delivery.
- Exit criterion — Documentation changes are reviewable and delivered through a normal PR: PASS (offline) — integration/e2e approval runs M6 pipeline, creates mocked PR, and base branch SHA is unchanged.
- Scope / free-build / secrets guardrails: PASS — no deferred surfaces, local adapters remain default, no secrets committed.
- CI readiness (`.github/workflows/ci.yml:22-26`): PASS — `ruff check src tests` and `ruff format --check src tests` pass.

### Independent Verification Runs
- `.venv/bin/ruff check src tests` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests` -> `102 files already formatted` (exit 0)
- `.venv/bin/pytest -q` -> `91 passed, 1 skipped, 2 warnings in 10.73s` (exit 0); skipped test is the pre-existing live-service RQ test
- `docker compose config -q` -> exit 0
- Inline Python checks:
  - `chunk_file` output for `src/difflore/api/routes/v1/{docs,router,pr}.py` now includes `module` chunks (`('module', 'docs', 1, 165)`, `('module', 'router', 1, 36)`, `('module', 'pr', 1, 131)`); reconstructed `router.py` has `prefix="/api/v1"` and `include_router`, and exact match vs. source is `True`
  - `discover_repository_docs(chunks)` on those real chunks returns `POST /api/v1/docs/propose`, `POST /api/v1/docs/{proposal_id}/approve`, `GET /api/v1/docs/{proposal_id}`, `POST /api/v1/pr/propose`, `POST /api/v1/pr/{proposal_id}/approve`, `GET /api/v1/pr/{proposal_id}`, `GET /api/v1/info`
  - `_validate_docs_target` with `indexed_files={"routes.py", "src/api/routes.py", "README.md"}`: `'py'` REJECTED `NotFoundError`, `'md'` REJECTED `NotFoundError`, `'routes.py'` ACCEPTED, `'GET /v1/jobs'` REJECTED, `'api'` ACCEPTED (generic target)
- `git status --short` -> modified `README.md`, `evals/datasets/m00_baseline_benchmark.json`, `src/difflore/api/deps.py`, `src/difflore/api/routes/v1/router.py`, `src/difflore/api/schemas.py`, `src/difflore/bot/discord_bot.py`, `src/difflore/rag/chunker.py`, `src/difflore/rag/indexer.py`; untracked `.agents/conversations/M07-docs-generation/`, `evals/fixtures/`, `src/difflore/api/routes/v1/docs.py`, `src/difflore/docs/`, and the 3 docs test files; review wrote only `review.md`.

### Prior Findings Status
- Finding 3 (from Round 2): Resolved — `src/difflore/rag/chunker.py:154-168` emits a `module` chunk for Python files containing `APIRouter` or `include_router`, so router prefixes and mounts survive chunk-only reconstruction; `src/difflore/rag/indexer.py:262-264` backfills missing file snapshots (`if not self.storage.exists(snap_key): self.storage.write_bytes(snap_key, raw_bytes)`) on the incremental unchanged-file skip path. Inline verification confirms prefixed routes and exact `router.py` reconstruction from real `chunk_file` output; unit test `test_discover_mounted_routes_from_real_chunk_file_output_and_custom_router_name` covers it.
- Finding 11 (from Round 2): Resolved — `_PY_ROUTE_DECORATOR_RE` (`discovery.py:24-27`) now matches `@<ident>.(get|post|put|patch|delete|options|head)`. Inline run discovers `GET /api/v1/info` with handler `api_info`; unit test asserts `("GET", "/api/v1/info", "api_info")`.
- Finding 12 (from Round 2): Resolved — `_matches_file_target` (`service.py:95-98`) matches only exact path, `/<target>` suffix, or exact basename. Inline run rejects `'py'` and `'md'` with `NotFoundError`; integration test asserts `"py"` raises `NotFoundError` with `not found in indexed repository`.

### Findings

No open findings.
