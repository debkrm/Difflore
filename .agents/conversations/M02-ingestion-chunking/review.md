# Milestone 2 Review Log

> Reviewer-only file. Append `## Review Round <N>` below after independently verifying `implementation.md` and Milestone 2 deliverables.

## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Clone repositories into isolated temporary workspaces: PASS — `IsolatedGitWorkspace` clones into `tempfile.TemporaryDirectory` with `core.hooksPath=/dev/null`, pinned branch/commit checkout, and cleans up on normal exit (`src/difflore/rag/git_workspace.py`); workspace is untracked outside the project and temp check showed `git ls-files` behavior. (Symlink containment gap: Finding 1.)
- Work item — Support branch and commit pinning so answers can identify the source revision: FAIL — commit pinning works for a single commit/branch, but indexing a second branch reuses the repository-wide `IndexedFile` row and restamps `commit_sha` without updating `branch_id`, wiping the first branch's index (Finding 2).
- Work item — Ignore generated files, binaries, vendored dependencies, secrets, and oversized files: PASS — `src/difflore/rag/filters.py` covers lockfiles/minified, `.env*` (except safe templates), key/cert extensions, ignored dirs, binary extensions, null bytes, and size; covered by unit test.
- Work item — Parse Python, JavaScript/TypeScript, Markdown, JSON, and YAML with Tree-sitter where available, with a safe text fallback: PASS — all seven grammars (`python`, `javascript`, `typescript`, `tsx`, `json`, `yaml`, `markdown`) load via `get_language`; parse errors/import failures return `None` and fall through to `chunk_text_fallback`. Caveat: Markdown parser output is discarded (Finding 3).
- Work item — Chunk code by function, class, method, module, and meaningful documentation section: PASS for code — Python, TS, and arrow-function chunking verified in unit tests with parent/child links and imports. Markdown section handling has defects (Finding 3).
- Work item — Preserve metadata (repository/commit, file path, symbol name/type, language, line range, imports/related symbols, parent/child): PASS — `CodeChunk` model columns and `ChunkCandidate` fields cover each item; Python parent/child and import metadata verified by test and temp output.
- Work item — Chunk Markdown, configuration, API specifications, and test files appropriately: FAIL — JSON/YAML configs and OpenAPI (`symbol_type=api_spec`) and test-file classification work, but Markdown chunking splits on headings inside fenced code blocks and assigns wrong parents (Finding 3).
- Work item — Store raw ingestion metadata and indexing status: PASS — `IndexedFile` (hash, size, line count, status, error, chunk count), `IndexingJob.progress_json`, `IndexingProgressEvent` rows, and `jobs/<id>/index_report.json` artifact; migration `0002_ingestion_and_chunks` round-trips with 0 metadata drift.
- Work item — Make indexing incremental using file hashes and commit comparisons: PASS for single-branch flow — content SHA-256 check plus `git diff --name-status` delta guard; integration test verifies commit1 → commit2 with unchanged file skipped and deleted file removed. Cross-branch corruption: Finding 2.
- Deliverable — Repository indexing worker: PASS — `repo_index` / `repo_reindex` dispatch in `src/difflore/worker/tasks.py`; e2e API → worker → status/chunks test passes.
- Deliverable — Parser/chunker library with unit tests for representative files: PASS — `src/difflore/rag/parsers.py`, `chunker.py`, `filters.py`; `tests/unit/test_filters_and_chunker.py` covers filtering, Python class/method/test, TS class/arrow, Markdown hierarchy, JSON/YAML/OpenAPI, and text fallback line ranges. Gaps: no JS-only, symlink, fenced-Markdown, or multi-branch tests (Findings 1–3).
- Deliverable — Indexing status API and progress events: PASS — `GET /api/v1/repositories/{id}/indexing-status`, `GET /api/v1/jobs/{id}/events` (JSON and `stream=true` SSE replay), progress events emitted at cloning/scanning/chunking/completed; e2e test verifies events and SSE payload.
- Deliverable — Re-index and incremental-index commands: PASS — `python -m difflore.rag.cli index|reindex` maps to `incremental`/`full` modes; not documented in README (Finding 6, Nit).
- Exit criterion — Indexing the same commit twice does not duplicate content: PASS — integration test repeats indexing at commit1 (`indexed_files=0`, `skipped_files=3`, chunk count unchanged); `full` mode deletes existing chunks for the same commit before re-inserting; unique constraint on `(repository_id, commit_sha, file_path, chunk_index)` backs this up.
- Exit criterion — Every retrieved chunk can be traced to an exact file and line range: PASS — 1-indexed `start_line`/`end_line` and `file_path` are stored on every chunk and verified for Python, TS, Markdown, JSON/YAML, and fallback text; temp output matched source lines. (Branch attribution defect is tracked in Finding 2.)
- Exit criterion — A failed file does not make the whole repository indexing job fail silently: PASS — integration test raises inside `chunk_file`, job still finishes with `failed_files=1`, `IndexedFile.status="failed"` with redacted error, warning log, and failed count in summary/progress. DB-error path isolation gap: Finding 5.
- Scope / free-build / secrets guardrails: PASS — no M3+ scope (no embeddings/Qdrant indexing/retrieval/agent/bot); only tree-sitter grammar dependencies added; no paid SaaS dependency; no secrets committed; `.env` and `*.pem` are excluded from indexing.

### Independent Verification Runs
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `56 files already formatted` (exit 0)
- `.venv/bin/pytest tests -v` -> `34 passed, 1 skipped, 1 warning in 1.24s` (exit 0); skipped test is `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset
- Temp script: Alembic `upgrade head` -> `compare_metadata` against `Base.metadata` -> `DIFF_COUNT: 0`; `downgrade 0001` then `upgrade head` -> `ALEMBIC_ROUNDTRIP_OK` (exit 0)
- `docker compose config -q` -> exit 0, no output
- `PYTHONPATH=src .venv/bin/python` language check -> `python True`, `javascript True`, `typescript True`, `tsx True`, `json True`, `yaml True`, `markdown True`
- Temp script: `chunk_file(Path("README.md"), "# Title\n\n```bash\n# install deps\npip install x\n```\n\n## Real Section\n\nBody\n")` -> `MD chunks: [('Title', 1, 3, None), ('install deps', 4, 7, None), ('Real Section', 8, 10, 1)]` (confirms fenced `# install deps` treated as heading and `Real Section` parented to it)
- Temp script: tracked symlink `leak.txt -> <outside temp file containing "TOKEN=outside-file-secret">` -> `tracked: leak.txt is_symlink: True is_file: True`, `ignored: False None`, `content: b'TOKEN=outside-file-secret\n'` (confirms symlink target is read and not filtered)
- Temp script: SQLite index of repo indexed at `main` commit then at `feature` commit -> after `main`: `files: [('app.py','057ab2b'), ('shared.py','057ab2b')]`, chunks stamped branch `06ee12c7`; after `feature`: `app.py` IndexedFile `commit_sha='893f21a'` but chunk branch stayed `06ee12c7`, `shared.py` chunks replaced and branch moved to `388b35e0`, summary `skipped_files=1` (confirms cross-branch overwrite/mismatch)
- `git status --short` -> only expected M2 modified/new files plus `.agents/conversations/M02-ingestion-chunking/`; no `.env`, artifacts, or temp files in the project tree
- `docker info` not run; live Docker Compose stack not started in this session

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: src/difflore/rag/indexer.py:211-224; src/difflore/rag/git_workspace.py:95-102

The indexer follows Git-tracked symlinks and reads their target bytes. A repository can commit a symlink such as `leak.txt -> /etc/passwd` or a path to a mounted secret file. `abs_path.is_file()` follows the link and returns `True`, `should_ignore_path` checks only the relative path/extension and file content, and `abs_path.read_bytes()` reads the target outside the isolated workspace. The content is then chunked and returned through `GET /api/v1/repositories/{id}/chunks`.

Expected:
- Per AGENTS.md §6, repository contents are untrusted. Symlinks must be skipped or rejected, or the resolved path must be verified to stay inside `ws.repo_dir` before reading. Add a test with a tracked symlink pointing outside the repository.

Evidence:
- `src/difflore/rag/indexer.py:211`: `if not abs_path.is_file():`; line 224: `raw_bytes = abs_path.read_bytes()`.
- `src/difflore/rag/git_workspace.py:95-102`: `list_tracked_files` returns every `git ls-files` entry, including symlinks.
- Temp repo check: `tracked: leak.txt is_symlink: True is_file: True`; `ignored: False None`; `content: b'TOKEN=outside-file-secret\n'` where the target file lived outside the cloned workspace.

## Finding 2

Severity: Major
Status: Open
Location: src/difflore/db/models.py:326, 360; src/difflore/rag/indexer.py:169-194, 238-259, 277-300, 395-415

Indexing state is keyed repository-wide by file path (`UniqueConstraint("repository_id", "file_path")`), not by branch or commit. Incremental indexing of a second branch reuses the first branch's `IndexedFile` rows and mutates them:
- Unchanged files (same hash) only update `existing.commit_sha` and `existing.branch_id`; their chunks get `chunk.commit_sha = resolved_commit` but keep the old `branch_id`.
- Changed files delete the existing chunks (which belonged to the other branch/commit) and insert new ones.
- Files that are absent on the newly indexed branch are deleted from the index.

As a result, indexing branch B destroys branch A's indexed state and produces chunks whose `commit_sha` and `branch_id` disagree. This breaks the work item "Support branch and commit pinning so answers can identify the source revision" and the versioned-knowledge goal.

Expected:
- Scope `IndexedFile` (and lookups/deletions) by branch or commit, for example a unique key including `branch_id` or storing files per indexed revision, and never mutate chunks that belong to another branch/commit. When content is unchanged across commits, keep branch/commit metadata consistent on both `IndexedFile` and `CodeChunk`. Add an integration test that indexes two branches at different commits and checks both remain traceable with correct branch and commit metadata.

Evidence:
- `src/difflore/db/models.py:326`: `__table_args__ = (UniqueConstraint("repository_id", "file_path"),)` on `IndexedFile`.
- `src/difflore/rag/indexer.py:250-257`: skip path sets `existing.commit_sha = resolved_commit`, `existing.branch_id = branch.id`, then only `chunk.commit_sha = resolved_commit` (no `chunk.branch_id` update).
- Temp branch test output: after `main` then `feature`, `app.py` chunk showed `commit_sha=893f21a` (feature) while its `branch_id` remained the `main` branch id (`06ee12c7`), and `shared.py` chunks moved from `main` to `feature`, so no `main` revision remains indexed.

## Finding 3

Severity: Minor
Status: Open
Location: src/difflore/rag/chunker.py:285-343, 477-483

Markdown chunking ignores the Tree-sitter parse tree. `chunk_file` creates the Markdown parser and calls `parser.parse(content_bytes)`, then discards the result and calls the regex-based `_chunk_markdown`, which matches every line starting with `#`. Headings inside fenced code blocks (for example shell comments `# install deps` in a README) become chunks and change the section hierarchy; setext headings (`===`/`---`) are not detected. This conflicts with "Parse ... Markdown ... with Tree-sitter where available" and "Chunk Markdown ... appropriately" / meaningful documentation sections and parent/child relationships.

Expected:
- Use the Tree-sitter Markdown tree (or at minimum make the heading scanner fence-aware and setext-aware) so code fences do not create sections and parent/child links match the real heading hierarchy. Add a unit test with a fenced code block containing `#` lines.

Evidence:
- `src/difflore/rag/chunker.py:477-483`: `parser = create_parser("markdown"); if parser is not None: parser.parse(content_bytes)`; the return value is unused; next lines call `_chunk_markdown`.
- Temp check output: `[('Title', 1, 3, None), ('install deps', 4, 7, None), ('Real Section', 8, 10, 1)]` for a README whose `# install deps` line is inside a ```` ```bash ```` block; `Real Section` is wrongly parented to the fence line.

## Finding 4

Severity: Minor
Status: Open
Location: src/difflore/rag/git_workspace.py:36-41, 56-70, 82-92; src/difflore/api/routes/v1/repositories.py:107-118

`clone_url` comes straight from the API request body and is passed to `git clone` as a positional argument without validation, while every git invocation also enables `-c protocol.file.allow=always`. A value starting with `-` is parsed by `git clone` as an option, and any local filesystem path is accepted as a clone source in the worker, even though local-path cloning is only needed for tests. This is untrusted input reaching a subprocess.

Expected:
- Validate `clone_url` before invoking git (for example allow only `https://` / `ssh://` / `git@` repository URLs and reject values starting with `-`), and keep `protocol.file.allow=always` limited to tests or explicit local-development configuration instead of the default worker path.

Evidence:
- `src/difflore/rag/git_workspace.py:63`: `"protocol.file.allow=always"` is set in `_run_git` for all commands.
- `src/difflore/rag/git_workspace.py:87-92`: `clone_args.extend([self.clone_url, str(target)])`.
- `src/difflore/api/routes/v1/repositories.py:113`: `"clone_url": request.clone_url` is placed into the job payload without scheme or prefix checks; `RepositoryIndexRequest.clone_url` only has `min_length=1`.

## Finding 5

Severity: Minor
Status: Open
Location: src/difflore/rag/indexer.py:304-326, 395-415

The per-file exception handler does not roll back or use a savepoint. If a failure occurs during `_replace_file_chunks` after `_upsert_indexed_file` has created and flushed a new `IndexedFile` row, `existing_by_path` does not yet contain that row. The handler then calls `_upsert_indexed_file(existing=None, ...)`, which inserts a second `IndexedFile` for the same `(repository_id, file_path)` and violates the unique constraint. That second error escapes the loop and fails the whole indexing job, and any partially flushed chunks or pending session state remain. The same missing rollback applies to any database error raised during the per-file work.

Expected:
- Wrap each file in a savepoint (`with self.session.begin_nested():`) or roll back to a clean state before recording the `failed` `IndexedFile` row, so errors in persistence are isolated per file just like chunker errors.

Evidence:
- `src/difflore/rag/indexer.py:279-301`: `_upsert_indexed_file` then `_replace_file_chunks`, then `existing_by_path[rel_posix] = file_row`.
- `src/difflore/rag/indexer.py:304-326`: `except Exception` reads `existing_by_path.get(rel_posix)` (still `None` for a new file) and calls `_upsert_indexed_file` again with no `session.rollback()` or savepoint.
- `src/difflore/rag/indexer.py:395-415`: `_upsert_indexed_file` inserts a new `IndexedFile` when `existing is None`; the unique constraint is at `src/difflore/db/models.py:326`.

## Finding 6

Severity: Nit
Status: Open
Location: README.md; src/difflore/rag/cli.py

The Milestone 2 deliverables include re-index and incremental-index commands and the new indexing status/progress API endpoints, but README.md was not updated with the CLI/API usage. A developer can discover them via `--help` and the OpenAPI schema, but the project docs do not describe how to register a repository, run `python -m difflore.rag.cli index`/`reindex`, or call the new endpoints.

Expected:
- Document the M2 indexing CLI commands and the repository/indexing-status/progress-events endpoints in README.md (including how `mode=incremental` and `mode=full` map to job types).

Evidence:
- `src/difflore/rag/cli.py` defines `build_parser` with `index` and `reindex` subcommands; `src/difflore/api/routes/v1/repositories.py` defines the new routes.
- `grep -n "rag\|index\|reindex" README.md` returned only line 49 (a test description); no M2 command or endpoint documentation is present.

Two Major findings (Finding 1: symlink path escape; Finding 2: cross-branch index corruption) and three Minor/Nit findings are open. Milestone 2 is not approved. Please run the `implementor` skill to address the open findings, then request review again.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Clone repositories into isolated temporary workspaces: PASS — `IsolatedGitWorkspace` still clones into a `TemporaryDirectory`; tracked symlinks are skipped and resolved paths are checked against `repo_root` before reading (`src/difflore/rag/indexer.py:215-225`); temp symlink test indexed only `safe.py`.
- Work item — Support branch and commit pinning so answers can identify the source revision: PASS — `IndexedFile` and `CodeChunk` `branch_id` are non-nullable; unique constraints include `branch_id` (`src/difflore/db/models.py:326, 360`); lookups and chunk deletions are scoped by `branch_id`; unchanged files update `chunk.branch_id` and `chunk.commit_sha` together (`indexer.py:258-267`); temp two-branch test kept both branches with correct `commit_sha` and `branch_id`; integration test `test_multi_branch_indexing_preserves_both_branches` passes.
- Work item — Ignore generated files, binaries, vendored dependencies, secrets, and oversized files: PASS — filters unchanged; symlink entries now also counted as ignored.
- Work item — Parse Python, JavaScript/TypeScript, Markdown, JSON, and YAML with Tree-sitter where available, with a safe text fallback: PASS — Markdown now uses `_chunk_markdown_tree` on the Tree-sitter AST (`chunker.py:317-391`); fallback `_chunk_markdown_fallback` is fence-aware; all grammars load and text fallback is intact.
- Work item — Chunk code by function, class, method, module, and meaningful documentation section: PASS — Python/JS/TS chunking unchanged and passing; Markdown sections now use Tree-sitter headings with correct hierarchy; fenced `# install deps` no longer creates a section (temp check `Title` 1-6, `Real Section` 8-10 parent 0); setext headings detected. Residual section boundary off-by-one: new Finding 1 (Minor).
- Work item — Preserve metadata (repository/commit, file path, symbol name/type, language, line range, imports/related symbols, parent/child): PASS — unchanged; branch/commit metadata now consistent across file and chunk rows.
- Work item — Chunk Markdown, configuration, API specifications, and test files appropriately: PASS — Markdown fences/setext/preamble fixed; configs, OpenAPI, test classification unchanged.
- Work item — Store raw ingestion metadata and indexing status: PASS — models/migration updated for branch-scoped keys; temp Alembic run gave `DIFF_COUNT: 0` and `ALEMBIC_ROUNDTRIP_OK`.
- Work item — Make indexing incremental using file hashes and commit comparisons: PASS — incremental same-branch behavior verified by existing integration test; cross-branch isolation verified by new integration test and temp script.
- Deliverable — Repository indexing worker: PASS — `repo_index` / `repo_reindex` dispatch unchanged; e2e API → worker test passes with `INGESTION_ALLOW_LOCAL_CLONE=true`.
- Deliverable — Parser/chunker library with unit tests for representative files: PASS — new tests cover fenced Markdown, setext headings, and `validate_clone_url`; all 30 unit tests pass.
- Deliverable — Indexing status API and progress events: PASS — status/events/SSE endpoints unchanged; new `branch` and `commit_sha` chunk filters added to `GET /api/v1/repositories/{id}/chunks`.
- Deliverable — Re-index and incremental-index commands: PASS — CLI unchanged; README now documents registration, index/reindex endpoints, status/SSE events, chunk listing, and CLI commands.
- Exit criterion — Indexing the same commit twice does not duplicate content: PASS — idempotency test still passes; branch-scoped unique constraints back this up.
- Exit criterion — Every retrieved chunk can be traced to an exact file and line range: PASS — line ranges and content remain exact; Markdown sections now include an extra boundary line (new Finding 1, Minor); content still matches the stored `start_line`/`end_line`.
- Exit criterion — A failed file does not make the whole repository indexing job fail silently: PASS — per-file savepoints isolate persistence failures; temp test raising a chunk-persistence error after writes left 0 partial chunks and one `failed` `IndexedFile` row with error message; new integration test passes.
- Scope / free-build / secrets guardrails: PASS — no M3+ scope; local clone is disabled by default (`ingestion_allow_local_clone=False`) and only enabled explicitly; no paid SaaS dependencies; no secrets committed.

### Independent Verification Runs
- `.venv/bin/ruff check src tests migrations` -> `All checks passed!` (exit 0)
- `.venv/bin/ruff format --check src tests migrations` -> `56 files already formatted` (exit 0)
- `.venv/bin/pytest tests -v` -> `38 passed, 1 skipped, 1 warning in 1.54s` (exit 0); skip is `tests/integration/test_live_services_rq.py::test_live_postgres_and_rq_worker_roundtrip` because `TEST_DATABASE_URL`/`TEST_REDIS_URL` are unset
- Temp script: Alembic `upgrade head` -> `compare_metadata` -> `DIFF_COUNT: 0`; `downgrade base` -> `upgrade head` -> `ALEMBIC_ROUNDTRIP_OK` (exit 0)
- `docker compose config -q` -> exit 0, no output
- Temp script: tracked symlink `leak.txt -> outside file` -> `symlink index: 1 1 ['safe.py']` (indexed 1, ignored 1, only `safe.py` stored; target content not read)
- Temp script: index `main` then `feature` -> `main [('app.py','main_fn',True), ('shared.py','shared',True)]`, `feature [('app.py','main_fn',True), ('feature.py','feat',True), ('shared.py','shared',True)]` (each chunk matches its own branch and commit)
- Temp script: raise in `_replace_file_chunks` after real writes for `bad.py` -> `savepoint: 1 1 bad_chunks: 0 bad_files: [('failed', 'DB flush error after write')]` (no partial chunks; failed row recorded; other file indexed)
- Temp script: Markdown cases -> `fence [('Title',1,6,None), ('Real Section',8,10,0)]`; `preamble [('README (preamble)',1,3), ('Title',3,5)]` with preamble text preserved; `setext [('Overview',1,4,None)]`; `noheading [('README (preamble)',1,1)]`; `nested` parent links `Setup->Title`, `Env->Setup`, `Usage->Title`; content check showed `Env 9-13 '### Env\n\nVars\n\n## Usage'` and preamble `'Intro text before heading.\n\n# Title'` (next heading line included)
- Temp script: `validate_clone_url` -> `--upload-pack=evil`, `/tmp/repo`, `file:///etc/passwd`, `ext::sh -c id` rejected; `https://github.com/a/b.git` and `git@github.com:a/b.git` accepted (exit 0)
- `git status --short` -> only expected M2 files plus `.agents/conversations/M02-ingestion-chunking/`; no `.env`, artifacts, or temp files in the project tree
- Live Docker Compose stack not started in this session (`docker compose up --build` not run)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `indexer.py:215-225` checks `abs_path.is_symlink()`, resolves with `strict=True`, and requires `is_relative_to(repo_root)` before `stat`/`read_bytes`; temp symlink test produced `indexed_files=1`, `ignored_files=1`, only `safe.py`; integration test `test_symlink_outside_workspace_is_ignored` passes.
- Finding 2 (from Round 1): Resolved — `models.py:326, 360` now key `IndexedFile` by `(repository_id, branch_id, file_path)` and `CodeChunk` by `(repository_id, branch_id, commit_sha, file_path, chunk_index)`; `branch_id` is non-nullable with `CASCADE`; migration `0002` matches metadata (`DIFF_COUNT: 0`); `indexer.py:174-183` scopes existing files by branch; `indexer.py:258-267` updates `chunk.branch_id` with `chunk.commit_sha`; temp two-branch run and `test_multi_branch_indexing_preserves_both_branches` both show separate, correctly attributed branches.
- Finding 3 (from Round 1): Resolved — Markdown chunking now parses the Tree-sitter tree via `_chunk_markdown_tree` (`chunker.py:317-391`) and uses a fence-aware fallback; temp fence check no longer splits on `# install deps` and `Real Section` parents to `Title`; setext works; new unit test passes. A related Minor boundary issue is recorded as Finding 1 below.
- Finding 4 (from Round 1): Resolved — `validate_clone_url` (`git_workspace.py:16-33`) rejects leading `-` and disallowed/local URLs unless `allow_local=True`; `_run_git` only adds `protocol.file.allow=always` when `allow_local` is true (`git_workspace.py:96-100`); API validates the URL with `settings.ingestion_allow_local_clone` (`repositories.py:115-118`); `Settings.ingestion_allow_local_clone` defaults to `False`; unit test and temp check confirm rejections.
- Finding 5 (from Round 1): Resolved — `indexer.py:290-330` wraps per-file upsert/chunk replacement and failed-row recording in `session.begin_nested()` savepoints; temp test raising after writes left zero partial chunks and one failed row with error; integration test `test_db_error_in_chunk_persistence_isolated_by_savepoint` passes.
- Finding 6 (from Round 1): Resolved — `README.md` now has a "Repository Ingestion & Chunking (Milestone 2)" section documenting registration, `mode=incremental`/`mode=full` job types, status/events/SSE/chunks endpoints, and `python -m difflore.rag.cli index|reindex` commands.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: src/difflore/rag/chunker.py:333-354

The new Tree-sitter Markdown section chunker sets `end_line` from the next child section's `start_point.row` (0-based) or from `sec_node.end_point.row + 1`, which includes the next sibling/parent heading line in the previous section's chunk. Observed: for a nested document, `### Env` chunk is lines 9-13 with content `'### Env\n\nVars\n\n## Usage'` while `## Usage` starts at line 13; for a preamble followed by `# Title` at line 3, the preamble chunk is lines 1-3 and contains `# Title`. The stored `start_line`/`end_line` still match the content, so traceability is intact, but adjacent chunks overlap on heading lines and the previous section includes the next section's heading.

Expected:
- Trim the last line of a section when it is the next section's heading line (for example stop at `next_section_start_row` minus one), so Markdown section chunks do not include the following heading. Add a unit assertion that no section content contains the next section's heading line.

Evidence:
- `src/difflore/rag/chunker.py:333-336`: `end_line = child_sections[0].start_point.row if child_sections else min(len(lines), sec_node.end_point.row + 1)`.
- Temp check output: `Env 9 13 1 '### Env\n\nVars\n\n## Usage'` and `README (preamble) 1 3 'Intro text before heading.\n\n# Title'`.

All Round 1 findings are resolved. One new Minor finding (Markdown section boundary overlap) is open and does not block approval. Deliverables, exit criteria, scope guardrails, and independent checks pass. Milestone 2 is approved.

## Review Round 3

Status: APPROVED

- **Date:** 2026-12-26
- **Reviewed Implementation Round:** Round 2 (live Docker Compose verification addendum)
- **Reviewer:** Buffy

### Live Verification Runs
- User ran `sudo docker compose up -d --build`; all 7 stack items built/started, `postgres`, `redis`, `api` healthy, `qdrant` and `worker` running; API reachable on `http://127.0.0.1:8000`.
- `GET /health` -> 200; `GET /ready` -> `{"status":"ready",...}` with `database`, `redis`, `qdrant`, `artifact_storage` all `ok`; `GET /api/v1/info` -> 200 version `0.1.0`, `llm_provider=ollama`, `embedding_provider=sentence_transformers`.
- Live API flow: `POST /api/v1/repositories` (`octocat/Hello-World`, default branch `master`) -> 201; `POST /api/v1/repositories/{id}/index` with `clone_url=file:///etc/passwd` -> 422 `validation_error` (`clone_url must use https://, ssh://, or git@host:path (local paths disabled)`).
- Live indexing: `POST /api/v1/repositories/{id}/index` with `https://github.com/octocat/Hello-World.git` -> 202, job `a095a36a-d4dc-4d63-b0e4-1ca72753e7e3`; worker ran it to `succeeded` (`attempts=1`) at commit `7fd1a60b01f91b314f59955a4e4d4e80d8edf11d`, `indexed_files=1`, `chunks_created=1`, `failed_files=0`; `artifact_ref=jobs/a095a36a-d4dc-4d63-b0e4-1ca72753e7e3/index_report.json`.
- `GET /api/v1/repositories/{id}/indexing-status` -> 200 with `indexed_files=1`, `total_chunks=1`, matching `latest_job`, and events `cloning`, `scanning`, `chunking`, `completed`.
- `GET /api/v1/repositories/{id}/chunks` -> 200, 1 chunk: `README`, language `text`, symbol `README`/`text`, lines 1-1, content `'Hello World!'`.
- `GET /api/v1/jobs/{job_id}/events` -> 200 with 4 stages; `?stream=true` -> 200 `text/event-stream; charset=utf-8`, includes `event: completed`.
- Negative remote test: `https://example.com/repo.git` passed request validation (`202`, expected because the validator allows any `https://` host) and failed in the worker (`attempts=1`, clone error `repository ... not found`); the later valid job on the same repository succeeded.
- `.venv/bin/pytest tests/integration/test_live_services_rq.py -v` with `TEST_DATABASE_URL=postgresql+psycopg://difflore:difflore@127.0.0.1:5432/difflore` and `TEST_REDIS_URL=redis://127.0.0.1:6379/0` -> `1 passed in 0.49s`.
- Cleanup: removed test artifact directory `artifacts/jobs/a095a36a-d4dc-4d63-b0e4-1ca72753e7e3`; `artifacts/` contains only `.gitkeep`; `git status --short` unchanged from Round 2. Test job/repository rows remain in the local Compose PostgreSQL database and the live-test Redis queue key; no source, config, test, or doc files were changed.

### Findings

No new blocking findings. Round 2 Finding 1 (Minor, Markdown section boundary overlap at `chunker.py:333-336`) remains Open and non-blocking. Milestone 2 remains approved.
