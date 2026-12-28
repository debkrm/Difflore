# Difflore Operations Runbook

## 1. Resource Requirements

| Component | Minimum (Dev / Small Team) | Recommended (Production) | Notes |
| --- | --- | --- | --- |
| `api` | 0.5 vCPU, 512 MB RAM | 2.0 vCPU, 2 GB RAM | FastAPI + SSE + Alembic startup migration |
| `worker` | 1.0 vCPU, 1 GB RAM | 2.0 vCPU, 4 GB RAM | Tree-sitter parsing, embedding, git clones |
| `postgres` | 0.5 vCPU, 512 MB RAM | 2.0 vCPU, 2 GB RAM | Persistent volume `postgres_data` |
| `redis` | 0.25 vCPU, 256 MB RAM | 1.0 vCPU, 768 MB RAM | AOF persistence (`--appendonly yes`), `noeviction` |
| `qdrant` | 1.0 vCPU, 1 GB RAM | 2.0 vCPU, 4 GB RAM | Persistent volume `qdrant_data` |
| `proxy` (Caddy) | 0.25 vCPU, 128 MB RAM | 0.5 vCPU, 256 MB RAM | TLS termination + security headers |
| `bot` (optional) | 0.25 vCPU, 256 MB RAM | 0.5 vCPU, 512 MB RAM | Discord Gateway (`/ask`, `/fix`, `/docs`, `/pr`) |
| `ollama` (optional) | 4.0 vCPU, 8 GB RAM | 4+ vCPU / GPU, 16 GB RAM | Local free-build LLM inference |

## 2. Docker Compose Deployment & Profiles

Core stack (API, Worker, Postgres, Redis, Qdrant):
```bash
cp .env.example .env
# Populate secrets in .env or /run/secrets/*
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

With TLS reverse proxy (`proxy` profile) and Discord bot (`bot` profile):
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile bot up -d
```

With local Ollama container (`ollama` profile):
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy --profile ollama up -d
```

## 3. Secret Injection

Production Compose mounts `./secrets:/run/secrets:ro` into `api`, `worker`, and `bot` with `SECRETS_DIR=/run/secrets` and enforces `AUTH_ENABLED=true`.
Place secret files in `./secrets/<field_name>` (or set `<ENV_NAME>_FILE`) so they override `.env` placeholders:
- `auth_secret_key` (`AUTH_SECRET_KEY_FILE` or `/run/secrets/auth_secret_key`)
- `auth_bootstrap_secret` (`AUTH_BOOTSTRAP_SECRET_FILE` or `/run/secrets/auth_bootstrap_secret`) — required for `POST /api/v1/auth/tokens`
- `openai_api_key`, `anthropic_api_key`, `discord_bot_token`, `github_token`, `github_webhook_secret`, `mcp_auth_tokens`

## 4. Monitoring, Metrics, and Alertable Health Checks

- **Liveness:** `GET /health`
- **Readiness:** `GET /ready` (verifies PostgreSQL, Redis, Qdrant, and artifact storage; returns `503` if degraded)
- **Alertable Health:** `GET /health/alerts` (returns `ok`, `warning` on DLQ backlog >= `WORKER_DLQ_ALERT_THRESHOLD`, or `critical` + `503` on dependency outage)
- **Prometheus Metrics:** `GET /metrics` (`difflore_http_requests_total`, `difflore_http_request_duration_ms`, `difflore_llm_tokens_total`, `difflore_llm_cost_usd_total`, `difflore_tool_calls_total`, `difflore_jobs_total`, `difflore_jobs_dlq_total`, `difflore_rate_limit_hits_total`)
- **Correlation:** `X-Request-ID` and `X-Trace-ID` are propagated on every request and emitted in structured JSON logs.

## 5. Dead-Letter Queue (DLQ) & Retention Operations

- Inspect dead-lettered jobs: `GET /api/v1/jobs/dlq`
- Replay a dead-lettered job: `POST /api/v1/jobs/{job_id}/replay`
- Run retention purge (dry-run first): `POST /api/v1/governance/retention/run?dry_run=true`
- Export workspace data: `GET /api/v1/workspaces/{workspace_id}/export`
- Disconnect repository (purges DB + Qdrant vectors + records audit): `DELETE /api/v1/repositories/{repository_id}`
