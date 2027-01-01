# v1.2 PR 4 — Live End-to-End Operational & MCP Validation Report

## Overview

This report records the live end-to-end operational validation of Difflore v1.2 against a production-profile Docker Compose stack, a real GitHub repository ([debkrm/SAMANVAY](https://github.com/debkrm/SAMANVAY)), PostgreSQL + Qdrant backup/restore disaster recovery, and Milestone 8 MCP interoperability.

### Environment & Configuration

- **Compose stack:** `docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy` (`postgres:16-alpine`, `redis:7-alpine`, `qdrant/qdrant:v1.13.4`, `difflore-api`, `difflore-worker`, `caddy:2.9-alpine` TLS proxy)
- **Production hardening active:** `DIFFLORE_ENV=production`, `AUTH_ENABLED=true`, `SECRETS_DIR=/run/secrets` (`./secrets:/run/secrets:ro`), Caddy TLS reverse proxy on `:80` / `:443`
- **LLM provider:** `gemini` (`gemini-3.5-flash-lite` via `GEMINI_API_KEY`)
- **Target GitHub repository:** `debkrm/SAMANVAY` (branch `main`, HEAD `433d15e72c0f7085cc6fb2c12fe4435205478420`)
- **Discord Gateway note:** `difflore-bot` image built cleanly (`docker compose --profile bot build bot`), while live Gateway WebSocket execution was skipped because `DISCORD_BOT_TOKEN` and `DISCORD_APPLICATION_ID` are not configured in this environment.

---

## 1. Production Docker Compose & Reverse Proxy Validation

All 6 production services started and reached healthy/running state (`postgres`, `redis`, `qdrant`, `api`, `worker`, `proxy`):

| Check | Endpoint / Command | Observed Result |
| --- | --- | --- |
| Liveness & security headers | `GET https://localhost/health` | `HTTP/2 200`, `environment="production"`, `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `X-Request-ID`, `X-Trace-ID` |
| Readiness probe | `GET https://localhost/ready` | `200`, `status="ready"` (`database`, `redis`, `qdrant`, `artifact_storage` all `ok`) |
| Alertable health check | `GET https://localhost/health/alerts` | `200`, `status="ok"`, `dlq_depth=0`, `alerts=[]` |
| External metrics block | `GET https://localhost/metrics` | `403` (blocked at Caddy proxy per `docker/Caddyfile`) |
| Internal metrics scrape | `GET http://127.0.0.1:8000/metrics` inside `api` | `200`, Prometheus counters (`difflore_http_requests_total`, etc.) |
| Bot image build | `docker compose ... --profile bot build bot` | Built cleanly (`exit 0`) |

---

## 2. Live GitHub Ingestion, `/ask`, `/fix`, `/docs`, and `/pr` (`debkrm/SAMANVAY`)

1. **Repository ingestion & Qdrant sync:**
   - Registered `debkrm/SAMANVAY` in workspace `pr4-live-validation` and ran full indexing job `cdcedee8-6c58-4dc7-9c1c-2a0d44bf0c50` via the RQ `worker` container (`mode="full"`).
   - Indexed `268` of `345` files (`77` ignored, `0` failed) producing `717` chunks at commit `433d15e72c0f7085cc6fb2c12fe4435205478420`, and synced `717` vectors/BM25 records into Qdrant (`POST /api/v1/repositories/{id}/embeddings/sync`).
2. **`/ask` & `/ask/stream` (SSE):**
   - `POST /api/v1/ask` returned `status="completed"`, `confidence="medium"`, `steps_used=1`, `tokens_used=2803`, and `3` grounded citations (`Backend/server.js`, `Backend/routes/communicationRoutes.js`, `Backend/routes/agencyMatching.js`).
   - `POST /api/v1/ask/stream` streamed `5` SSE events (`status`, `plan`, `status`, `status`, `final`) through Caddy (`flush_interval -1`).
3. **`/fix` (proposal-only):**
   - `POST /api/v1/fix` diagnosed a simulated `Backend/server.js` `TypeError` (`status="diagnosed"`, `bug_category="type_error"`, `classifier_confidence=0.8821`, `diagnosis_confidence="medium"`, `3` citations) without mutating the repository.
4. **`/docs/propose`:**
   - `POST /api/v1/docs/propose` targeting lines `11-22` of `README.md` (`test_command="none"`) returned `200` (`status="awaiting_approval"`, `touched_files=["README.md"]`, `3` citations, persisted artifact `docs/fad5086988e14afd8548977ee42ea2cb/proposed.diff`).
   - Note: An initial unguided `README.md` docs prompt failed validation (`422`) when the model targeted line `204` beyond the `char_budget` window of the `808`-line `README.md`; constraining instructions to the visible header section (`11-22`) succeeded.
5. **Approval-gated `/pr` (`debkrm/SAMANVAY` PR `#1`):**
   - `POST /api/v1/pr/propose` (`test_command="none"`) returned `200` (`status="awaiting_approval"`, `proposal_id=c400e274-691f-4996-8c65-b3daa1632309`, `touched_files=["Backend/server.js"]`).
   - `POST /api/v1/pr/{proposal_id}/approve` (`approved=True`, `push_branch=True`) cloned `debkrm/SAMANVAY`, created isolated working branch `difflore/pr4-live-check-1798817567`, applied the diff, committed `a698a26e7a9d0715bcc9eb60dd721301a108194e`, pushed to origin, and opened **`https://github.com/debkrm/SAMANVAY/pull/1`** (`status="pr_created"`, `pr_number=1`, artifact `pr/8f4110a172f249cb8ac4ce2d9616e9d5/applied.diff`).
6. **Usage & audit persistence:**
   - `GET /api/v1/usage/summary` recorded `9` tasks (`index`, `ask`, `fix`, `docs`, `pr`), `12,154` tokens, `717` indexed chunks.
   - `GET /api/v1/audit/events` recorded `workspace_create`, `create_branch`, `apply_patch`, `git_diff`, `git_commit`, and `open_pull_request`.

---

## 3. PostgreSQL & Qdrant Backup and Restore Drill

1. **Backup (`./scripts/backup.sh /tmp/pr4_backups`):**
   - Created `postgres.dump` (`3.0M`), `qdrant-difflore_chunks.snapshot` (`40M`), and `SHA256SUMS`.
2. **Simulated loss / mutation:**
   - Created sentinel workspace `pr4-backup-sentinel` (`201`) in PostgreSQL and deleted collection `difflore_chunks` (`200`) from Qdrant.
3. **Restore (`./scripts/restore.sh /tmp/pr4_backups/20270101T153502Z`):**
   - Verified `SHA256SUMS` (`OK`), restored PostgreSQL via `pg_restore --clean --if-exists`, and uploaded the Qdrant snapshot via `http://qdrant:6333`.
4. **Post-restore verification:**
   - Sentinel workspace `pr4-backup-sentinel` was rolled back (`workspaces=['pr4-live-validation']`).
   - Database retained `268` indexed files and `717` chunks; Qdrant hybrid retrieval returned `3` grounded hits (`Backend/server.js`, `Backend/routes/userRoutes.js`, `Backend/middleware/authMiddleware.js`).
   - `GET /ready` returned `ready` and `GET /health/alerts` returned `ok`.

---

## 4. Milestone 8 MCP Interoperability Validation

External MCP validation ran against **Claude Desktop** (`/usr/bin/claude-desktop` via `~/.config/Claude/claude_desktop_config.json`), `POST https://localhost/api/v1/mcp` (HTTP JSON-RPC 2.0), and `difflore-mcp` (stdio JSON-RPC 2.0 subprocess):

- **Claude Desktop live connection:** Updated `~/.config/Claude/claude_desktop_config.json` (`difflore` entry launching `.venv/bin/python -m difflore.mcp.server`) with the workspace-scoped `reader` token for `pr4-live-validation` (`5aed34bd-f218-406c-9907-ca8555a05966`) against `docker compose up -d`. Verified in `~/.config/Claude/logs/mcp.log` and `~/.config/Claude/logs/mcp-server-difflore.log` (`2027-01-01T16:05:54Z`–`16:05:56Z`) that Claude Desktop connected cleanly and completed `initialize`, `notifications/initialized`, `tools/list`, and `resources/list` without disconnection, and verified the exact Claude Desktop command/env executes `search_code` against `debkrm/SAMANVAY` (`17` tools, `4` resources).

| Check | Transport | Result |
| --- | --- | --- |
| Missing / invalid bearer token | HTTP | `401 Unauthorized` |
| `initialize`, `tools/list`, `resources/list` (`reader`) | HTTP & Stdio | `difflore-mcp` `1.1.0`, `17` tools, `4` `difflore://` resources |
| `resources/read` (`.../debkrm/SAMANVAY/summary`) | HTTP | `200`, returned indexed repository summary |
| `tools/call` `search_code` (`debkrm/SAMANVAY`) | HTTP & Stdio | `200`, grounded hits (`isError=false`) |
| `tools/call` `github_list_pull_requests` (`debkrm/SAMANVAY`) | HTTP | `200`, returned live PR `#1` |
| `reader` calling `apply_patch` | HTTP | `403`, `-32003` (`lacks 'write' scope`) |
| `writer` calling `apply_patch` without `approval_id` | HTTP | `isError=true`, `error_code="approval_required"` |
| Cross-workspace `resources/read` (`other-workspace` token) | HTTP | `401`, `-32001` (`not a member of the configured workspace`) |
| PostgreSQL `AuditEvent` logging | HTTP & Stdio | Persisted `mcp:search_code`, `mcp:github_list_pull_requests`, `mcp.resources/read`, `mcp:apply_patch` (`failed:forbidden` & `failed:approval_required`) |

---

## 5. Issues Uncovered & Fixed During Live Validation

1. **`docker/Dockerfile.api` lacked `git` and `pytest`:** `PrService.approve_and_execute()` runs `TaskGitWorkspace` (`git`) and `run_tests` (`pytest`) inside the `api` container; added `git` (`apt-get`) and `"pytest>=8.3,<9.0"` (matching `pyproject.toml`) to `docker/Dockerfile.api`.
2. **`/pr` & `/docs` on repositories without a test runner (`debkrm/SAMANVAY`):** Added `validate_proposal_test_command()` and `build_pr_action_list()` in `src/difflore/pr/service.py` (reused by `src/difflore/docs/service.py`) so proposals can explicitly declare `test_command="none"` in the approval `action_bundle` while keeping `validate_test_command()` strict for `run_tests`.
3. **`scripts/backup.sh` & `scripts/restore.sh` under `docker-compose.prod.yml`:** Added executable permissions (`chmod +x`) and Compose-internal `api -> http://qdrant:6333` fallback when Qdrant port `6333` is not published on `127.0.0.1`.
4. **`difflore-mcp` stdio `search_code` returned `service_unavailable`:** `run_stdio_server()` in `src/difflore/mcp/server.py` previously omitted `retrieval_service`; wired `QdrantChunkStore`, `create_embedding_adapter`, and optional `CacheStore` into `run_stdio_server()`.
