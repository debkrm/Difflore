# ADR-0001: Locked v1 Architecture and Free-Build Stack

- **Status:** Accepted
- **Date:** 2026-12-19
- **Milestone:** M00 — Product Definition and Safety Boundaries
- **Source:** [MILESTONES.md](../../MILESTONES.md) (Sections 1 & 2)

---

## 1. Context

Difflore spans multiple demanding engineering domains: hybrid code RAG, autonomous tool-using agents, MCP interoperability, asynchronous job orchestration, and safe Git/CI workflows. Attempting to support multiple chat platforms, multiple Git providers, every programming language, and hosted cloud infrastructure simultaneously in v1 creates severe scope risk, operational complexity, and mandatory SaaS costs for an individual developer.

To keep v1 focused, reproducible, and verifiable, Difflore enforces the **Free-Build Rule**: the entire core workflow (repository ingestion, hybrid retrieval, `/ask`, `/fix`, `/docs`, `/pr`, and MCP tooling) must run locally on a single developer machine using only free accounts (Discord, GitHub), Docker, and local compute—without mandatory paid LLM APIs, managed vector databases, paid Slack plans, S3 accounts, or hosted CI dependencies.

---

## 2. Decisions

The following architectural choices are locked for v1 (`M00`–`M10`):

| Domain | Locked Decision | Rationale |
| --- | --- | --- |
| **Chat Surface** | Discord Gateway bot with slash commands, buttons, and modals | Gateway WebSocket avoids needing a public webhook URL or tunnel during local development; native buttons/modals cleanly support interactive approval gates. |
| **Repository Provider** | GitHub | Provides repository, branch, commit, diff, issue, webhook, and pull-request APIs on a free developer plan and aligns with `/pr`. |
| **Initial Languages & Parsing** | Tree-sitter for Python, JavaScript/TypeScript, Markdown, JSON, and YAML + graceful text fallback | Covers Difflore's own codebase and common web/backend repos with open-source AST parsing and no paid indexing service; unsupported text files degrade safely while binaries/vendored/secrets are skipped. |
| **LLM Runtime** | Ollama-compatible local model adapter (default) + shared interface for optional hosted adapters | Eliminates mandatory per-token API spend during development and testing while keeping OpenAI/Anthropic-compatible providers swappable via configuration. |
| **Embeddings** | Local Sentence Transformers-compatible embedding adapter | Zero per-request embedding cost; isolated behind an embedding provider interface for future replacement. |
| **Vector & Lexical Search** | Qdrant in Docker (dense vectors + built-in BM25 text index) | Single open-source search engine handles both semantic vector retrieval and exact-identifier BM25 lexical ranking with metadata filtering, avoiding an extra search service (e.g., Elasticsearch/OpenSearch). |
| **Primary Database** | PostgreSQL in Docker | Mature relational persistence for users, workspaces, repositories, branches, conversations, indexing jobs, tool executions, and audit events. |
| **Cache, Locks & Queue** | Redis in Docker + RQ worker | Lightweight queuing, distributed locks, rate limiting, and safe short-lived caching with minimal operational overhead compared to Celery/RabbitMQ. |
| **Artifact Storage** | Mounted local filesystem volume behind a storage interface | Stores logs, unified diffs, test reports, and generated artifacts in single-host Docker deployments without requiring an S3 bucket. |
| **API & Streaming** | FastAPI with versioned routes and Server-Sent Events (SSE) | Clean typed HTTP/JSON API with unidirectional SSE streaming for agent progress and responses (simpler than bidirectional WebSockets). |
| **MCP Integration** | Difflore MCP server + GitHub as sole external MCP integration | Reuses already-required GitHub credentials without introducing another vendor; exposes Difflore's retrieval/diagnostic tools and resources to external MCP clients. |
| **Deployment** | Docker Compose (`api`, `worker`, `postgres`, `redis`, `qdrant`, artifact volume) | Single-command local and single-host deployment (`docker compose up`) with zero orchestration platform overhead. |

---

## 3. Target Architecture Topology

```text
Discord Gateway Bot (/ask, /fix, /docs, /pr, approval buttons)
     |
     v
FastAPI API (versioned routes + GitHub webhooks + SSE stream)
     |
     +---- Agent Orchestrator ---- Tool Registry (read-only default; approval-gated writes)
     |             |                    |-- Read-only: search_code, read_file, list_repository,
     |             |                    |              get_git_history, search_web
     |             |                    '-- Mutating:  write_file, apply_patch, run_tests, git_diff,
     |             |                                   create_branch, git_commit, open_pull_request
     |             |
     |             +---- Hybrid RAG Pipeline
     |                        |-- Tree-sitter parser & semantic chunker (+ text fallback)
     |                        |-- Local Sentence Transformers embeddings
     |                        |-- Qdrant BM25 lexical index + dense vector index
     |                        '-- Reranker & citation-preserving context assembler
     |
     +---- MCP Server (exposed Difflore tools & resources) + GitHub external MCP
     +---- PostgreSQL (users, workspaces, repos, branches, conversations, jobs, audit events)
     +---- Redis + RQ Worker (async indexing/agent jobs, distributed locks, rate limits, cache)
     +---- Mounted Artifact Volume (logs, unified diffs, test outputs, reports)
```

---

## 4. Consequences

### Positive Consequences

- **Zero Mandatory SaaS Cost:** Developers can clone, start the stack with Docker Compose, and execute the full vertical slice locally.
- **Reduced Operational Surface:** Combining dense vectors and BM25 inside Qdrant, using RQ on Redis, and using a mounted artifact volume keeps the Compose topology to five core services (`api`, `worker`, `postgres`, `redis`, `qdrant`).
- **Safety by Architecture:** Separating read-only tools from mutating tools and routing mutations through isolated per-task workspaces protects primary branches from agent errors and prompt injection.
- **Clear Extension Points:** Adapter interfaces for LLM, embeddings, chat surface, repository provider, queue, and artifact storage prevent lock-in while keeping v1 implementation small.

### Tradeoffs & Operational Assumptions

- **Local Hardware Requirements:** Running local Ollama models and Sentence Transformers embeddings assumes adequate developer RAM/VRAM or CPU tolerance for slower local inference latency; developers with stricter latency/quality needs can opt into hosted LLM adapters.
- **Single-Host Scale Limits:** RQ, local mounted volumes, and single-node Docker Compose target single-host/small-team workloads rather than multi-region high availability.
- **Deferred Breadth:** Teams using Slack, GitLab, Jira, or non-v1 programming languages (beyond plain-text fallback) must wait for post-v1 adapter milestones.

### Upgrade Paths (Post-v1)

| Subsystem | v1 Implementation | Planned Upgrade Path (Behind Interface) |
| --- | --- | --- |
| Chat Surface | Discord Gateway adapter | Add Slack adapter implementing the shared chat interface. |
| Artifact Storage | Local mounted volume adapter | Add S3-compatible object storage adapter for multi-host deployments. |
| Background Worker | Redis + RQ | Evaluate Celery or Temporal if multi-stage DAG workflows outgrow RQ. |
| LLM / Embeddings | Ollama + Sentence Transformers | Enable hosted OpenAI/Anthropic or vLLM/TEI endpoints via config. |
| External MCP | GitHub MCP only | Add Jira, Linear, or read-only Postgres MCP connectors in later phases. |
