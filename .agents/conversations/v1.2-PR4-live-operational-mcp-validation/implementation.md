## Implementation Round 1

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.2-PR4-live-operational-mcp-validation
- **Scope / Findings Addressed:** Initial v1.2 PR 4 implementation (`v1.2_roadmap.md` §3 — Live End-to-End Operational & MCP Validation)

### Completed Work
- `.agents/conversations/v1.2-PR4-live-operational-mcp-validation/milestone.md`: Created PR 4 milestone contract from `v1.2_roadmap.md` §3 reflecting user selections (`gemini-3.5-flash-lite`, target repo `debkrm/SAMANVAY`, core + Caddy `proxy` Compose stack, skipping live Discord `bot` Gateway without `DISCORD_BOT_TOKEN`).
- `docker/Dockerfile.api`: Installed `git` (`apt-get`) and `pytest` so `TaskGitWorkspace` and `run_tests` work inside the production `api` container during `/pr` and `/docs` approval execution.
- `src/difflore/pr/service.py` & `src/difflore/docs/service.py`: Added `validate_proposal_test_command()` and shared `build_pr_action_list()` supporting explicit `test_command="none"` in `/pr` and `/docs` approval bundles for repositories without a test runner (while keeping `validate_test_command()` strict for `run_tests`).
- `scripts/backup.sh` & `scripts/restore.sh`: Made scripts executable (`chmod +x`) and added Compose-internal `api -> http://qdrant:6333` snapshot/upload fallback when `docker-compose.prod.yml` does not publish Qdrant port `6333` on `127.0.0.1`.
- `src/difflore/mcp/server.py`: Wired `QdrantChunkStore`, `create_embedding_adapter`, and optional `CacheStore` into `run_stdio_server()` so `difflore-mcp` stdio supports `search_code` identically to `/api/v1/mcp`.
- `tests/unit/test_v12_pr4_operational_fixes.py`: Added unit tests covering `validate_proposal_test_command("none")`, `build_pr_action_list()`, `PrService.approve_and_execute(..., test_command="none")`, and `run_stdio_server()` `RetrievalService` wiring.
- `docs/v12-pr4-operational-readiness.md`: Documented live production Compose + Caddy TLS validation, `debkrm/SAMANVAY` ingestion (`268` files, `717` chunks) and `/ask`, `/ask/stream` (SSE), `/fix`, `/docs/propose`, and `/pr` (`https://github.com/debkrm/SAMANVAY/pull/1`), PostgreSQL + Qdrant backup/restore drill, HTTP + `difflore-mcp` stdio MCP interoperability & scope/audit verification, and the 4 production issues resolved.

### Verification Checks Run
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exit 0
- `.venv/bin/pytest -q` -> `170 passed, 1 skipped, 3 warnings in 60.84s` (exit 0)
- `git diff -- .env.example` -> empty; secret scan -> only test placeholder `token="ghp_test"` in `tests/unit/test_v12_pr4_operational_fixes.py:185`
- Live Docker Compose + Caddy TLS checks (`https://localhost/health` -> `200`, `/ready` -> `ready`, `/health/alerts` -> `ok`, `/metrics` via proxy -> `403`, internal `/metrics` -> `200`, `bot` image build -> exit 0)
- Live `debkrm/SAMANVAY` ingestion (`268` files, `717` chunks), `/ask` (`3` citations), `/ask/stream` (`5` SSE events), `/fix` (`diagnosed`, `type_error`), `/docs/propose` (`200`, `awaiting_approval`), `/pr` approval -> opened `https://github.com/debkrm/SAMANVAY/pull/1` (`commit a698a26e7a9d0715bcc9eb60dd721301a108194e`)
- Live backup/restore drill (`./scripts/backup.sh` -> `3.0M` `postgres.dump` + `40M` `qdrant-difflore_chunks.snapshot` + `SHA256SUMS`; deleted Qdrant collection + added sentinel workspace; `./scripts/restore.sh` rolled back sentinel and restored `268` files / `717` chunks / Qdrant search hits / `/ready=ready`)
- Live HTTP `/api/v1/mcp` + `difflore-mcp` stdio JSON-RPC validation (`17` tools, `4` resources, `search_code`, live `github_list_pull_requests`, `reader` mutating `403`, `writer` unapproved `approval_required`, cross-workspace `401`, and `AuditEvent` persistence)

### Assumptions & Tradeoffs
- Local gitignored `.env` (`GITHUB_TOKEN`, `LLM_PROVIDER=gemini`) and gitignored `./secrets/` (`auth_secret_key`, `auth_bootstrap_secret`, `mcp_auth_tokens`) were used for live validation; `.env.example` remains placeholder-only.
- Live Discord Gateway WebSocket execution was skipped because `DISCORD_BOT_TOKEN` / `DISCORD_APPLICATION_ID` are unset; `difflore-bot` image build was verified.
- Host `freebuff` CLI (`0.2.40`) is an interactive TUI without a headless `-p` mode, so external MCP client verification drove `difflore-mcp` stdio and `/api/v1/mcp` HTTP directly via JSON-RPC subprocess/HTTP clients.
- Changes sit uncommitted on `feat/v1.2-pr3-retrieval-cross-encoder` (alongside pre-existing untracked `gnome-ext-hanabi/`) because `.git/` is read-only inside the sandbox; stage/commit on a dedicated `feat/v1.2-pr4-*` branch outside the sandbox excluding `gnome-ext-hanabi/`.

### Known Issues / Notes for Reviewer
- None.


## Implementation Round 2

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.2-PR4-live-operational-mcp-validation
- **Scope / Findings Addressed:** Added live **Claude Desktop** MCP interoperability verification (`v1.2_roadmap.md` §3 PR 4)

### Completed Work
- `docs/v12-pr4-operational-readiness.md`: Updated Section 4 to record live **Claude Desktop** (`/usr/bin/claude-desktop`) MCP interoperability evidence against `python -m difflore.mcp.server` (`~/.config/Claude/logs/mcp.log` and `~/.config/Claude/logs/mcp-server-difflore.log` confirming `Server started and connected successfully`, `initialize`, `notifications/initialized`, `tools/list`, and `resources/list` at `2027-01-01T16:05:54Z`–`16:05:56Z`), plus subprocess execution of Claude Desktop's exact config (`17` tools, `4` resources, `search_code` on `debkrm/SAMANVAY`).

### Verification Checks Run
- Live **Claude Desktop** (`/usr/bin/claude-desktop` with `~/.config/Claude/claude_desktop_config.json` against `docker compose up -d`) -> `~/.config/Claude/logs/mcp.log` & `mcp-server-difflore.log` confirmed `initialize` (`id=0`), `notifications/initialized`, `tools/list` (`id=1`), and `resources/list` (`id=2`) all succeeded cleanly.
- Subprocess check of exact Claude Desktop `difflore` command/env (`cwd='/'`) -> `Init: {'name': 'difflore-mcp', 'version': '1.1.0'}`, `Tools: 17`, `Resources: 4`, `search_code ok: True`.
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (from Round 1; no code/test files modified in Round 2).

### Assumptions & Tradeoffs
- `~/.config/Claude/claude_desktop_config.json` (user home config outside repo) was updated with the workspace-scoped `reader` token for `pr4-live-validation`; `claude-desktop` and `docker compose` were stopped cleanly after log verification.

### Known Issues / Notes for Reviewer
- None.


## Implementation Round 3

- **Status:** READY FOR REVIEW
- **Date:** 2027-01-01
- **Milestone:** v1.2-PR4-live-operational-mcp-validation
- **Scope / Findings Addressed:** Addresses Review Round 1 Findings 1, 2, 3, and 4 (and documents Finding 5 git-tree state) and replaces `freebuff` references with Claude Desktop

### Completed Work
- `.agents/conversations/v1.2-PR4-live-operational-mcp-validation/milestone.md` (**Finding 1**): Updated Work Item 4 and Verification Commands to specify **Claude Desktop** (`/usr/bin/claude-desktop` via `~/.config/Claude/claude_desktop_config.json`) as the external MCP client instead of `freebuff` CLI.
- `docs/v12-pr4-operational-readiness.md` (**Finding 1 & Finding 3**): Updated Section 4 to document live **Claude Desktop** MCP validation cleanly without `freebuff` caveats, and updated Section 5 to note `"pytest>=8.3,<9.0"` in `docker/Dockerfile.api`.
- `v1.2_roadmap.md`: Replaced `Freebuff CLI` with **Claude Desktop** in PR 4 scope and added PR 4 measured results (`Implementation Round 3 — READY FOR REVIEW`).
- `secrets/auth_secret_key`, `secrets/auth_bootstrap_secret`, `secrets/mcp_auth_tokens` (**Finding 2**): Restricted file permissions to `0600` (`chmod 0600 secrets/*`).
- `docker/Dockerfile.api` (**Finding 3**): Pinned `pytest` installation to `"pytest>=8.3,<9.0"` matching `pyproject.toml`.
- `tests/unit/test_v12_pr4_operational_fixes.py` (**Finding 4**): Added `test_docs_service_propose_docs_accepts_test_command_none()` verifying `DocsService.propose_docs(..., test_command="none")` stores `action_bundle["test_command"] == "none"` and omits `run_tests(...)` from `action_bundle["actions"]`.

### Verification Checks Run
- `stat -c '%a %n' secrets/*` -> `600 secrets/auth_bootstrap_secret`, `600 secrets/auth_secret_key`, `600 secrets/mcp_auth_tokens` (exit 0)
- `.venv/bin/ruff format --check src tests scripts` -> `142 files already formatted` (exit 0)
- `.venv/bin/ruff check src tests scripts` -> `All checks passed!` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot config --quiet` -> exit 0
- `.venv/bin/pytest -q` -> `171 passed, 1 skipped, 3 warnings in 60.22s` (exit 0)
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml build api && docker run --rm difflore-api python -m pytest --version` -> `pytest 8.4.2` (exit 0)

### Assumptions & Tradeoffs
- **Finding 5:** `.git/` is read-only inside the sandbox, so PR 4 changes remain uncommitted on `feat/v1.2-pr3-retrieval-cross-encoder`; once approved, stage and commit PR 4 files on a dedicated `feat/v1.2-pr4-live-operational-mcp-validation` branch outside the sandbox while excluding `gnome-ext-hanabi/`.

### Known Issues / Notes for Reviewer
- None.
