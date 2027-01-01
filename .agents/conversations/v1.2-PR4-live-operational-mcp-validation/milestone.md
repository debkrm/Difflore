# v1.2 PR 4 — Live End-to-End Operational & MCP Validation (`v1.2_roadmap.md` §3)

## Goal
Move validated `v1.2` capabilities from production-shaped to production-proven via live Docker Compose, GitHub workflow, backup/restore, and external MCP client validation.

## Work Items
1. **Production Docker Compose Validation (`api`, `worker`, `postgres`, `redis`, `qdrant`, `proxy`)**
   - Validate `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy` startup, Alembic migrations, `/health`, `/ready`, `/health/alerts`, `/metrics`, Caddy TLS/reverse proxy headers, `/metrics` `403` external block, and SSE streaming headers.
   - Generate ephemeral local runtime secrets under `./secrets/` (`auth_secret_key`, `auth_bootstrap_secret`, `mcp_auth_tokens`) while keeping `.env.example` placeholder-only.
   - Note: Live `bot` Discord Gateway connection is skipped because `DISCORD_BOT_TOKEN` / `DISCORD_APPLICATION_ID` are not configured (image build/config validation may still be checked).
2. **Live GitHub Ingestion, `/ask`, `/fix`, `/docs`, and Approval-Gated `/pr`**
   - Using `LLM_PROVIDER=gemini` (`gemini-3.5-flash-lite`) and user-provided `GITHUB_TOKEN` + target test GitHub repository, ingest the test repository via worker job, execute `/ask` (with SSE stream), `/fix` (proposal mode), `/docs`, and approval-gated `/pr` end-to-end, confirming a real pull request is opened and audit/usage records are persisted.
3. **PostgreSQL + Qdrant Backup & Restore Drill**
   - Execute `./scripts/backup.sh` against the live Docker Compose PostgreSQL and Qdrant services, verify `SHA256SUMS`, induce/verify state change or clean restore target, run `./scripts/restore.sh`, and confirm data integrity plus `/ready` and `/health/alerts`.
4. **Milestone 8 MCP Interoperability (External MCP Client)**
   - Validate Difflore's MCP server (`difflore-mcp` / `python -m difflore.mcp.server` stdio and `/api/v1/mcp` HTTP) using **Claude Desktop** (`/usr/bin/claude-desktop` via `~/.config/Claude/claude_desktop_config.json`) plus auth-scope enforcement (`reader` vs `writer`, cross-workspace denial, approval-gated mutating rejection without `ActionApproval`, and PostgreSQL `AuditEvent` persistence).
5. **v1.2 Evaluation & Operational Readiness Report (`docs/`)**
   - Document all live exercise evidence, observed metrics, bugs/fixes discovered during live validation (if any), and operational readiness status in `docs/v12-pr4-operational-readiness.md`, and run regression checks (`ruff`, `pytest`).

## Verification Commands
- `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy config --quiet`
- Live Compose stack health, `/ready`, `/health/alerts`, Caddy proxy checks
- Live GitHub ingestion + `/ask` + `/fix` + `/docs` + `/pr` verification
- `./scripts/backup.sh` & `./scripts/restore.sh` drill verification
- External MCP client (Claude Desktop) + `/api/v1/mcp` scope/audit verification
- `.venv/bin/ruff format --check src tests scripts`
- `.venv/bin/ruff check src tests scripts`
- `.venv/bin/pytest -q`
