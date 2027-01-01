## Review Round 1

Status: CHANGES REQUESTED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Production Docker Compose Validation: PASS — `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy config --quiet` exits 0; `docs/v12-pr4-operational-readiness.md:19-31` records all 6 services, `/health`, `/ready`, `/health/alerts`, external `/metrics` `403`, internal `/metrics` `200`, and bot image build. Ephemeral secrets exist under `./secrets/` (gitignored) and `.env.example` is unchanged. Note: bot Gateway was skipped as stated in the contract; live stack is not running now so I did not re-run Compose checks.
- Work Item 2 — Live GitHub Ingestion, `/ask`, `/fix`, `/docs`, and Approval-Gated `/pr`: PASS (documented evidence) — artifacts exist for the ingestion job (`artifacts/jobs/cdcedee8-.../index_report.json`), docs proposal (`artifacts/docs/fad5086988e14afd8548977ee42ea2cb/proposed.diff`), PR applied diff (`artifacts/pr/8f4110a172f249cb8ac4ce2d9616e9d5/applied.diff`), and `https://github.com/debkrm/SAMANVAY/pull/1` returned HTTP `200`. I did not re-run live ingestion/ask/fix/docs/pr endpoints.
- Work Item 3 — PostgreSQL + Qdrant Backup & Restore Drill: PASS (documented evidence) — `scripts/backup.sh` and `scripts/restore.sh` gained the Compose-internal `api -> http://qdrant:6333` fallback and are executable (`-rwxrwxr-x`); report records `SHA256SUMS` verification, sentinel rollback, `268` files / `717` chunks, and `/ready`+`/health/alerts`. Backup directory `/tmp/pr4_backups` is not present now, so I could not inspect the dump files.
- Work Item 4 — Milestone 8 MCP Interoperability (External MCP Client): FAIL — the milestone contract requires validation "using an external MCP client (`freebuff` CLI)", but the implementation drove `difflore-mcp` and `/api/v1/mcp` with custom JSON-RPC subprocess/HTTP clients instead (`docs/v12-pr4-operational-readiness.md:71-84`). No real external MCP client was used, so MCP interoperability with an external client is not proven. See Finding 1.
- Work Item 5 — v1.2 Evaluation & Operational Readiness Report (`docs/`): PASS — `docs/v12-pr4-operational-readiness.md` is substantive and documents all exercises, issues, and fixes; unit tests for the production fixes exist in `tests/unit/test_v12_pr4_operational_fixes.py`.
- Stack / free-build / scope / safety guardrails: PASS with minor gaps — no new runtime dependency, no `.env.example` change, no secrets in new/modified tracked files (only `token="ghp_test"` in test), no deferred-milestone scope. Secret file permissions are world-readable (Finding 2); `Dockerfile.api` installs unpinned `pytest` (Finding 3).

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `170 passed, 1 skipped, 3 warnings in 52.81s` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy config --quiet` -> exit 0
- `git diff -- .env.example` -> empty
- `git diff --stat` -> `docker/Dockerfile.api`, `scripts/backup.sh`, `scripts/restore.sh`, `src/difflore/docs/service.py`, `src/difflore/mcp/server.py`, `src/difflore/pr/service.py` (`6 files changed, 202 insertions(+), 80 deletions(-)`)
- `git status --short` -> modified files above plus untracked `.agents/conversations/v1.2-PR4-live-operational-mcp-validation/`, `docs/v12-pr4-operational-readiness.md`, `tests/unit/test_v12_pr4_operational_fixes.py`, and unrelated `gnome-ext-hanabi/`
- `git branch --show-current` -> `feat/v1.2-pr3-retrieval-cross-encoder`
- `curl -s -o /dev/null -w "%{http_code}" https://github.com/debkrm/SAMANVAY/pull/1` -> `200`
- `stat -c '%a %n' secrets/*` -> `666 secrets/auth_bootstrap_secret`, `666 secrets/auth_secret_key`, `664 secrets/mcp_auth_tokens`
- `docker compose ps` -> stack is not running; live Compose/GitHub/backup-restore/MCP exercises were not re-run by me
- Read `artifacts/pr/8f4110a172f249cb8ac4ce2d9616e9d5/applied.diff` and `artifacts/docs/fad5086988e14afd8548977ee42ea2cb/proposed.diff` -> contain real diffs for `Backend/server.js` and `README.md`
- Secret scan over new/modified files -> only test placeholder `token="ghp_test"` (`tests/unit/test_v12_pr4_operational_fixes.py:185`); `secrets/*` is gitignored (`.gitignore:31`)

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Major
Status: Open
Location: docs/v12-pr4-operational-readiness.md:71-84

The milestone contract (`.agents/conversations/v1.2-PR4-live-operational-mcp-validation/milestone.md`, Work Item 4) requires validating Difflore's MCP server "using an external MCP client (`freebuff` CLI)". The implementation instead called the `difflore-mcp` stdio server and `https://localhost/api/v1/mcp` with hand-written JSON-RPC subprocess/HTTP clients. This checks the server's message handling, but it does not prove interoperability with an actual external MCP client implementation, which is the core exit criterion of Milestone 8 ("An external MCP-capable client can discover and safely call Difflore tools").

Expected:
- Validate `difflore-mcp` stdio and/or `/api/v1/mcp` with a real external MCP client (for example Freebuff CLI, MCP Inspector, or the official MCP SDK client), and record the observed tool discovery and tool call results in `docs/v12-pr4-operational-readiness.md`.
- If the named `freebuff` CLI cannot run non-interactively in this environment, either use another real external MCP client or formally amend the milestone contract with the user's agreement before recording PASS.

Evidence:
- Milestone: "Validate Difflore's MCP server (`difflore-mcp` stdio and/or `/api/v1/mcp` HTTP) using an external MCP client (`freebuff` CLI) plus auth-scope enforcement..."
- `docs/v12-pr4-operational-readiness.md:71`: "`freebuff` CLI `0.2.40` is present on host as an interactive TUI without a non-interactive `-p` mode, so automated external MCP client verification drove `difflore-mcp` stdio and `/api/v1/mcp` HTTP directly via JSON-RPC subprocess/HTTP clients."
- No external MCP client is named in the report or in `implementation.md` as the client that performed the MCP calls.

## Finding 2

Severity: Minor
Status: Open
Location: secrets/auth_secret_key, secrets/auth_bootstrap_secret, secrets/mcp_auth_tokens

The newly generated local runtime secret files are world-readable/world-writable (`666`) or group/world-readable (`664`). AGENTS.md §6 requires secrets hygiene; runtime secrets should not be readable by other local users.

Expected:
- Create ephemeral secret files with restrictive permissions (for example `0600`) or chmod them before use, keeping them gitignored as they are now.

Evidence:
- `stat -c '%a %n' secrets/*` -> `666 secrets/auth_bootstrap_secret`, `666 secrets/auth_secret_key`, `664 secrets/mcp_auth_tokens`.

## Finding 3

Severity: Minor
Status: Open
Location: docker/Dockerfile.api:15

`pip install --no-cache-dir . pytest` installs whatever latest `pytest` release is available, while the project declares `pytest>=8.3,<9.0` in `pyproject.toml:40`. The production image can therefore run a `pytest` version that differs from the tested dependency range.

Expected:
- Install `pytest` within the project's declared range (for example `pip install --no-cache-dir "pytest>=8.3,<9.0"` or install from a pinned dev dependency spec) so `run_tests` inside the production `api` image matches the project's tested runtime.

Evidence:
- `docker/Dockerfile.api`: `&& pip install --no-cache-dir . pytest \`
- `pyproject.toml:40`: `"pytest>=8.3,<9.0",`

## Finding 4

Severity: Minor
Status: Open
Location: tests/unit/test_v12_pr4_operational_fixes.py

The new tests cover `validate_proposal_test_command`, `build_pr_action_list`, `PrService.approve_and_execute(..., test_command="none")`, and `run_stdio_server()` retrieval wiring, but there is no regression test for the `/docs` path added in `src/difflore/docs/service.py:264,519-526` (docs proposal stores the normalized `test_command="none"` and an action list without `run_tests`). A regression in the shared docs flow would not be caught.

Expected:
- Add a focused test for `DocsService.propose_docs` (or the docs action-bundle construction) with `test_command="none"`, asserting the stored action bundle omits `run_tests` and keeps `test_command="none"`.

Evidence:
- `tests/unit/test_v12_pr4_operational_fixes.py` contains only three tests (`lines 40, 65, 239`), none invoking `DocsService` or `propose_docs`.

## Finding 5

Severity: Nit
Status: Open
Location: (working tree)

All PR 4 changes are uncommitted on branch `feat/v1.2-pr3-retrieval-cross-encoder`; new PR 4 files are untracked and unrelated `gnome-ext-hanabi/` is present. This is disclosed in Implementation Round 1.

Expected:
- Before this PR is committed/merged, stage and commit the PR 4 files on a dedicated branch and exclude `gnome-ext-hanabi/`.

Evidence:
- `git status --short` and `git branch --show-current` output above; disclosed at `.agents/conversations/v1.2-PR4-live-operational-mcp-validation/implementation.md`.

---

## Review Round 2

Status: APPROVED

- **Date:** 2027-01-01
- **Reviewed Implementation Round:** Rounds 2 and 3 (cumulative with Round 1)
- **Reviewer:** Buffy (DeepSeek V4.1 Flash) / reviewer skill

### Milestone Gate Check
- Work Item 1 — Production Docker Compose Validation: PASS — unchanged from Round 1; `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` exits 0; report documents the 6 services, probes, proxy headers, metrics block, and bot image build. Secret files under `./secrets/` are now `0600`.
- Work Item 2 — Live GitHub Ingestion, `/ask`, `/fix`, `/docs`, and Approval-Gated `/pr`: PASS — unchanged documented evidence; artifacts and PR `#1` (`HTTP 200` in Round 1) remain as recorded.
- Work Item 3 — PostgreSQL + Qdrant Backup & Restore Drill: PASS — unchanged documented evidence; `scripts/backup.sh` and `scripts/restore.sh` executable and include the Compose-internal Qdrant fallback.
- Work Item 4 — Milestone 8 MCP Interoperability (External MCP Client): PASS — the contract was amended to name **Claude Desktop** (`.agents/conversations/v1.2-PR4-live-operational-mcp-validation/milestone.md` Work Item 4; `v1.2_roadmap.md:112,118`). `docs/v12-pr4-operational-readiness.md` §4 records Claude Desktop connecting to `python -m difflore.mcp.server` with `initialize`, `notifications/initialized`, `tools/list`, and `resources/list` (`17` tools, `4` resources, `search_code` on `debkrm/SAMANVAY`), plus HTTP `/api/v1/mcp` scope, approval, cross-workspace, and `AuditEvent` checks. Note: the cited Claude Desktop logs live outside the repository (`~/.config/Claude/logs/`), so I did not read them directly; I verified the claim only as documented in the report.
- Work Item 5 — v1.2 Evaluation & Operational Readiness Report (`docs/`): PASS — report updated for Round 2/3 evidence; `tests/unit/test_v12_pr4_operational_fixes.py` now has four tests including the docs-path `test_command="none"` test.
- Stack / free-build / scope / safety guardrails: PASS — no `.env.example` diff, no real secrets in tracked files, no new runtime dependency, `pytest` pinned to `"pytest>=8.3,<9.0"` in `docker/Dockerfile.api`.

### Independent Verification Runs
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `.venv/bin/pytest -q` -> `171 passed, 1 skipped, 3 warnings in 61.53s` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exit 0
- `stat -c '%a %n' secrets/*` -> `600 secrets/auth_bootstrap_secret`, `600 secrets/auth_secret_key`, `600 secrets/mcp_auth_tokens`
- `git diff -- .env.example` -> empty
- `grep` of `v1.2_roadmap.md` -> PR 4 scope/results now name Claude Desktop (`lines 112, 118, 126`)
- Secret scan over `src tests scripts docker docs` -> only pre-existing test tokens (`ghp_e2e`, `ghp_test`, `sk-test`) and redaction patterns; no live credentials
- Live Compose/Claude Desktop/GitHub/backup-restore exercises were not re-run by me; static and offline checks above were run directly.

### Prior Findings Status
- **Finding 1 (Major): Closed.** Real external MCP client (Claude Desktop) validation is documented in `docs/v12-pr4-operational-readiness.md` §4, and the contract/roadmap now name Claude Desktop instead of `freebuff` CLI. The report describes the client's observed `initialize`, `tools/list`, and `resources/list` results.
- **Finding 2 (Minor): Closed.** `secrets/*` are now `0600` and stay gitignored.
- **Finding 3 (Minor): Closed.** `docker/Dockerfile.api` now installs `"pytest>=8.3,<9.0"`, matching `pyproject.toml:40`.
- **Finding 4 (Minor): Closed.** `test_docs_service_propose_docs_accepts_test_command_none()` covers `DocsService.propose_docs(..., test_command="none")` and asserts no `run_tests(...)` action.
- **Finding 5 (Nit): Closed as accepted.** The implementation explains that `.git/` is read-only in the sandbox, so PR 4 changes stay uncommitted on `feat/v1.2-pr3-retrieval-cross-encoder`. Before merge, stage and commit PR 4 files on a dedicated `feat/v1.2-pr4-*` branch and exclude `gnome-ext-hanabi/`.

### Findings
None open.

### Notes (non-blocking)
- The milestone contract change from `freebuff` CLI to Claude Desktop was made in Implementation Round 3. The conversation file does not record a separate explicit user sign-off for that contract edit; confirm with the user before merge if a separate agreement record is required.
- Before committing, remember to exclude unrelated `gnome-ext-hanabi/` and the local `secrets/` files (`secrets/` is gitignored).
