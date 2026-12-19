# ADR-0001: Locked v1 Architecture and Free-Build Stack

> **Status:** Stub (To be completed in Milestone 0 — Product definition and safety boundaries).
> See [MILESTONES.md](../../MILESTONES.md) Section 1 & Section 2.

## Context

TODO (Milestone 0): Document the problem constraints, single-developer local/free-build requirement, and rationale behind locking the v1 stack.

## Decisions

Summarize and formalize the locked v1 choices from `MILESTONES.md`:
- Chat surface: Discord Gateway bot (Slack deferred)
- Repository provider: GitHub
- Languages & parsing: Python, JS/TS, Markdown, JSON, YAML via Tree-sitter + text fallback
- LLM & embeddings: Ollama-compatible local LLM + local Sentence Transformers embeddings by default (optional hosted adapters)
- Storage & retrieval: Qdrant (vector + BM25), PostgreSQL, Redis + RQ worker, mounted local artifact volume
- Streaming & integration: FastAPI + SSE, GitHub MCP first
- Deployment: Docker Compose (`api`, `worker`, `postgres`, `redis`, `qdrant`, artifact volume)

## Consequences

- TODO: Record tradeoffs, operational assumptions, and upgrade paths (e.g., S3 adapter, Celery, Slack adapter).
