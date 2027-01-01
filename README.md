<div align="center">
  <img src="./docs/assets/logo.png" alt="Difflore Logo" width="180" />
  <h1>Difflore</h1>
  <p>
    <strong>Repository-aware AI engineering assistant with Tree-sitter hybrid RAG, approval-gated code &amp; doc workflows, and MCP integration.</strong>
  </p>
  <p>
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
    <img src="https://img.shields.io/badge/Version-v1.3.0-brightgreen.svg" alt="Version: v1.3.0" />
    <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB.svg" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED.svg" alt="Docker Compose" />
  </p>
</div>

---

Difflore connects to your GitHub repositories, indexes code and documentation with Tree-sitter AST chunking + Qdrant hybrid search (dense vectors + BM25), and powers grounded engineering workflows across **FastAPI + SSE**, **Discord (`/ask`, `/fix`, `/docs`, `/pr`)**, and **MCP**.

Every mutating action (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request`) is isolated in a task workspace, gated behind explicit user approval, and recorded in an immutable audit trail.

## Key Capabilities

- **Tree-Sitter Hybrid RAG:** AST-aware chunking for Python, JavaScript/TypeScript, Markdown, JSON, and YAML with line-range traceability and Qdrant dense + BM25 hybrid retrieval.
- **Read-Only `/ask` Agent:** Bounded ReAct Q&A with SSE streaming, strict `<untrusted_repository_data>` prompt-injection isolation, and commit-pinned `[repo@sha:path#Lx-Ly]` citations.
- **Proposal-Only `/fix` Diagnosis:** Normalizes stack traces, classifies failure types, and generates statically validated unified diffs with targeted test plans—without touching the repository.
- **Approval-Gated `/pr` & `/docs` Workflows:** Generates code or grounded documentation patches, runs allowlisted tests in an isolated workspace, and opens GitHub PRs only after explicit approval.
- **MCP Server & External Integrations:** Workspace-scoped Model Context Protocol server (`difflore-mcp` stdio & HTTP JSON-RPC) with GitHub MCP adapter.
- **Production Hardened (v1.0.0):** Caddy TLS termination, HMAC-SHA256 bearer auth & workspace RBAC, per-user/workspace Redis rate limits, Prometheus `/metrics`, `/health/alerts`, RQ dead-letter queue replay, PostgreSQL + Qdrant backup/restore scripts, and cost/usage attribution.
- **Reproducible Evaluation Suite (v1.1.0):** Experiment-fingerprinted Qdrant collections, `embed_query`/`embed_documents` separation, BGE + Cross-Encoder acceptance gates, 90-case `dev`/`frozen_test` benchmark, isolated patch verification, and multi-provider LLM runner (`offline`, `ollama`, `groq`, `gemini`).
- **Live Grounding, Expanded Retrieval & Operational Validation (v1.2.0):** Line-numbered file/diff grounding across `/ask`, `/fix`, `/docs`, and `/pr`, 30-case 5-category frozen retrieval benchmark (`m12_retrieval_frozen.json`), live Docker Compose + Caddy TLS + GitHub PR + PostgreSQL/Qdrant DR drill, and verified Claude Desktop + HTTP/stdio MCP interoperability.
- **LangChain & LangGraph Cutover (v1.3.0):** All concrete LLM (`Ollama`, `OpenAI`, `Groq`, `Gemini`, `Anthropic`) and embedding (`HuggingFace`/`SentenceTransformers`, `Ollama`, `OpenAI`) adapters powered by LangChain `BaseChatModel`/`Embeddings`, and `ReadOnlyAgentOrchestrator` compiled over a LangGraph `StateGraph` (`seed_retrieval` -> `reason_step` -> `execute_tool`/`finalize`) with full test and eval parity.
- **Free-Build Ready:** Runs 100% locally with Ollama (`llama3.1:8b`) and Sentence Transformers / hash embeddings with `$0.00` SaaS cost; optional Groq, Google Gemini, OpenAI, and Anthropic adapters sit behind the same `LLMAdapter` interface.

## Architecture & Stack

| Layer | Technology |
| --- | --- |
| **API & Streaming** | FastAPI + Uvicorn + Server-Sent Events (SSE) |
| **Agent & Adapters** | LangGraph (`StateGraph`) + LangChain (`BaseChatModel`, `Embeddings`) |
| **Chat Surface** | Discord Gateway Bot (`/ask`, `/fix`, `/docs`, `/pr`) |
| **Background Jobs** | Redis + RQ Worker (`with_scheduler=True`, exponential backoff, DLQ) |
| **Database & Migrations** | PostgreSQL 16 + SQLAlchemy 2.0 + Alembic |
| **Vector & Lexical Search** | Qdrant (dense vectors + BM25 sparse vectors + RRF fusion) |
| **Code Parsing** | Tree-sitter (Python, JS/TS, Markdown, JSON, YAML + line fallback) |
| **Reverse Proxy & TLS** | Caddy 2 (`docker/Caddyfile`) |
| **Protocol** | MCP (`difflore-mcp` stdio & `/api/v1/mcp`) |

## Quickstart

### 1. Local Development Stack

```bash
cp .env.example .env
docker compose up --build
```

Verify health and readiness:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

### 2. Production Docker Compose (with Caddy TLS & Secrets)

```bash
# Create strong secrets (mounted read-only at /run/secrets)
openssl rand -hex 32 > secrets/auth_secret_key
openssl rand -hex 32 > secrets/auth_bootstrap_secret

# Start core stack + TLS reverse proxy (optional: --profile bot, --profile ollama)
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile proxy up -d
```

See [Operations Runbook](./docs/operations-runbook.md), [Security Review](./docs/security-review.md), and [Disaster Recovery](./docs/disaster-recovery.md) for full production operations, monitoring, and backup/restore procedures (`./scripts/backup.sh` & `./scripts/restore.sh`).

## Core Workflows

### Repository Ingestion

```bash
# Register a repository
curl -X POST http://localhost:8000/api/v1/repositories \
  -H "Content-Type: application/json" \
  -d '{"owner": "debkrm", "name": "Difflore", "default_branch": "main"}'

# Trigger incremental or full indexing
curl -X POST http://localhost:8000/api/v1/repositories/<REPO_ID>/index \
  -H "Content-Type: application/json" \
  -d '{"clone_url": "https://github.com/debkrm/Difflore.git", "branch": "main", "mode": "incremental"}'
```

### `/ask`, `/fix`, `/pr`, and `/docs`

```bash
# Read-only codebase Q&A (synchronous or /api/v1/ask/stream for SSE)
curl -X POST http://localhost:8000/api/v1/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How does rate limiting work?", "repository": "debkrm/Difflore"}'

# Bug diagnosis proposal (unified diff + test plan, no repo mutation)
curl -X POST http://localhost:8000/api/v1/fix \
  -H "Content-Type: application/json" \
  -d '{"error_input": "AssertionError: expected 12, got 7", "repository": "debkrm/Difflore"}'

# Approval-gated code PR (/pr/propose -> /pr/<id>/approve)
curl -X POST http://localhost:8000/api/v1/pr/propose \
  -H "Content-Type: application/json" \
  -d '{"task": "Add retry logic to fetch_data", "repository": "debkrm/Difflore"}'

# Grounded documentation PR (/docs/propose -> /docs/<id>/approve)
curl -X POST http://localhost:8000/api/v1/docs/propose \
  -H "Content-Type: application/json" \
  -d '{"target": "README", "repository": "debkrm/Difflore"}'
```

To enable the Discord Gateway bot, set `DISCORD_BOT_TOKEN` and `DISCORD_APPLICATION_ID` in `.env` and run `docker compose --profile bot up --build` (or `difflore-bot` locally).

## Evaluation & Benchmarks

Difflore includes frozen evaluation benchmarks (`evals/datasets/`), a reproducible MIT-licensed, secret-filtered training corpus (`scripts/build_m10_corpus.py`), baseline model versioning (`ModelRegistry`), and a provider-independent 90-case LLM evaluation runner (`scripts/run_llm_eval.py`) supporting `offline`, `ollama`, `groq`, and `gemini` (configure `GROQ_API_KEY` / `GEMINI_API_KEY` in `.env` without modifying production defaults). See [Milestone 10 Evaluation Report](./docs/m10-evaluation-report.md), [v1.1 PR 5 Multi-Provider LLM Evaluation Report](./docs/v11-pr5-multi-provider-llm-eval.md), [v1.2 PR 3 Retrieval & Cross-Encoder Report](./docs/v12-pr3-retrieval-cross-encoder-eval.md), [v1.2 PR 4 Operational Readiness Report](./docs/v12-pr4-operational-readiness.md), and [Model Registry Notes](./docs/m10-model-registry.md).

## Local Testing

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

ruff check src tests
ruff format --check src tests
pytest tests/unit -v
```

## Documentation

- [Product Requirements (PRD)](./docs/prd.md) & [Threat Model](./docs/threat-model.md)
- [Milestones & Roadmap](./MILESTONES.md)
- [v1.1 Multi-Provider LLM Evaluation Report](./docs/v11-pr5-multi-provider-llm-eval.md)
- [v1.2 Retrieval & Cross-Encoder Report](./docs/v12-pr3-retrieval-cross-encoder-eval.md)
- [v1.2 Operational Readiness Report](./docs/v12-pr4-operational-readiness.md)
- [Operations Runbook](./docs/operations-runbook.md)
- [Security Review](./docs/security-review.md)
- [Cost & Usage Report](./docs/cost-usage-report.md)
- [Disaster Recovery Procedure](./docs/disaster-recovery.md)
- [MCP Server Guide](./docs/mcp-server.md)

## License

Difflore is released under the [MIT License](./LICENSE).
