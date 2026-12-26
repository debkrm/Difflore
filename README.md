# Difflore

Repository-aware AI engineering assistant combining code-aware hybrid RAG,
approval-gated agent tools, and MCP integration.

> **Current Phase:** Milestone 1 (Repository & Backend Foundation) — see
> [MILESTONES.md](./MILESTONES.md) for the full roadmap and
> [AGENTS.md](./AGENTS.md) for agent behavioral and workflow rules.

## Quickstart (One-Command Local Stack)

1. Optional: copy the placeholder environment template if you want to customize settings:

   ```bash
   cp .env.example .env
   ```

2. Start the entire stack (`api`, `worker`, `postgres`, `redis`, `qdrant`, and mounted `./artifacts` volume):

   ```bash
   docker compose up --build
   ```

3. Verify health, readiness, and submit a sample background job:

   ```bash
   curl http://localhost:8000/health
   curl http://localhost:8000/ready
   curl -X POST http://localhost:8000/api/v1/jobs \
     -H "Content-Type: application/json" \
     -d '{"job_type": "sample", "payload": {"message": "hello difflore"}}'
   ```

## Repository Ingestion & Chunking (Milestone 2)

Register a repository, trigger incremental or full indexing, and inspect status, progress events, or chunks:

```bash
# 1. Register a repository
curl -X POST http://localhost:8000/api/v1/repositories \
  -H "Content-Type: application/json" \
  -d '{"owner": "debkrm", "name": "Difflore", "default_branch": "main"}'

# 2. Trigger incremental (mode=incremental -> repo_index) or full re-index (mode=full -> repo_reindex)
curl -X POST http://localhost:8000/api/v1/repositories/<REPO_ID>/index \
  -H "Content-Type: application/json" \
  -d '{"clone_url": "https://github.com/debkrm/Difflore.git", "branch": "main", "mode": "incremental"}'

# 3. Check indexing status, progress events (JSON or SSE), and chunks
curl http://localhost:8000/api/v1/repositories/<REPO_ID>/indexing-status
curl http://localhost:8000/api/v1/jobs/<JOB_ID>/events
curl http://localhost:8000/api/v1/jobs/<JOB_ID>/events?stream=true
curl http://localhost:8000/api/v1/repositories/<REPO_ID>/chunks
```

Run incremental or full re-indexing directly via the CLI:

```bash
python -m difflore.rag.cli index --repository-id <REPO_ID> --clone-url https://github.com/debkrm/Difflore.git --branch main
python -m difflore.rag.cli reindex --repository-id <REPO_ID> --clone-url https://github.com/debkrm/Difflore.git --branch main
```

## Read-Only `/ask` Agent & Discord Gateway Bot (Milestone 4)

Query an indexed repository via the synchronous or SSE streaming API:

```bash
# Synchronous /ask
curl -X POST http://localhost:8000/api/v1/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How does health check work?", "repository": "debkrm/Difflore"}'

# Streaming SSE /ask
curl -N -X POST http://localhost:8000/api/v1/ask/stream \
  -H "Content-Type: application/json" \
  -d '{"question": "How does health check work?", "repository": "debkrm/Difflore"}'
```

To run the Discord Gateway `/ask` bot:

1. Set `DISCORD_BOT_TOKEN` and `DISCORD_APPLICATION_ID` in `.env`.
2. Start either via Docker Compose (`bot` profile) or locally:

```bash
# Docker Compose (connects to http://api:8000)
docker compose --profile bot up --build

# Or locally against a running API
difflore-bot
# or: python -m difflore.bot.discord_bot
```

## Bug Diagnosis & `/fix` Proposal Mode (Milestone 5)

Diagnose a failure log or stack trace and generate a statically validated unified diff proposal (without modifying the repository):

```bash
curl -X POST http://localhost:8000/api/v1/fix \
  -H "Content-Type: application/json" \
  -d '{"error_input": "AssertionError: expected 12, got 7", "repository": "debkrm/Difflore"}'
```

The Discord bot also registers `/fix` (`error_input`, optional `repository`, `branch`, `test_target`), returning the bug category, confidence, root cause, proposed diff preview, and targeted test plan.

## Safe Code Changes & `/pr` Workflow (Milestone 6)

Propose a controlled code change (e.g., adding retry logic) and require explicit user confirmation before creating a working branch, running pre/post tests in an isolated workspace, committing, and opening a GitHub PR:

```bash
# 1. Propose change (returns proposal_id and action bundle)
curl -X POST http://localhost:8000/api/v1/pr/propose \
  -H "Content-Type: application/json" \
  -d '{"task": "Add retry logic to fetch_data", "repository": "debkrm/Difflore"}'

# 2. Explicitly approve and execute (requires workspace member identity)
curl -X POST http://localhost:8000/api/v1/pr/<proposal_id>/approve \
  -H "Content-Type: application/json" \
  -d '{"approved": true, "user_external_id": "discord:123456"}'

# 3. Check proposal / execution status (workspace-scoped)
curl "http://localhost:8000/api/v1/pr/<proposal_id>?workspace_id=<workspace_id>"
```

Set `GITHUB_TOKEN` (with repo push + pull request permissions) in `.env` for authenticated GitHub HTTPS pushes and PR creation. The Discord bot also registers `/pr` (`task`, optional `repository`, `branch`, `test_command`) with interactive **Approve & Run Tests** / **Reject** buttons. Every mutating tool (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request`) is gated on an approved `ActionApproval` record and persisted in `audit_events`.

## Documentation Generation & `/docs` Workflow (Milestone 7)

Discover API routes, schemas, symbol-to-test-to-doc links, and stale or missing documentation sections, then propose a validated documentation diff delivered through the Milestone 6 approval-gated PR workflow:

```bash
# 1. Propose grounded documentation update (returns proposal_id, discovery report, and citations)
curl -X POST http://localhost:8000/api/v1/docs/propose \
  -H "Content-Type: application/json" \
  -d '{"target": "README", "repository": "debkrm/Difflore"}'

# 2. Explicitly approve and execute (reuses M6 isolated workspace, tests, commit, and PR creation)
curl -X POST http://localhost:8000/api/v1/docs/<proposal_id>/approve \
  -H "Content-Type: application/json" \
  -d '{"approved": true, "user_external_id": "discord:123456"}'

# 3. Check documentation proposal status (workspace-scoped)
curl "http://localhost:8000/api/v1/docs/<proposal_id>?workspace_id=<workspace_id>"
```

The Discord bot also registers `/docs` (`target`, optional `instructions`, `repository`, `branch`) with the same **Approve & Run Tests** / **Reject** confirmation buttons. Proposals are restricted to documentation files, checked for Markdown formatting and grounded source citations, and saved as `docs/<request_id>/proposed.diff` and `docs/<request_id>/discovery.json` artifacts.

## Local Development & Testing

```bash
python -m venv .venv
# Activate .venv, then:
pip install -e ".[dev]"

ruff check src tests
ruff format --check src tests
pytest tests/unit -v
```

### Test Conventions

- `tests/unit/`: Fast, isolated tests using SQLite/in-memory fakes (no external services required).
- `tests/integration/`: Tests verifying Alembic migrations, PostgreSQL/SQLite persistence, Redis primitives, and artifact storage. Set `TEST_DATABASE_URL` and `TEST_REDIS_URL` (e.g. against running `docker compose up -d postgres redis`) to run `tests/integration/test_live_services_rq.py` against real PostgreSQL + Redis + RQ `SimpleWorker`.
- `tests/e2e/`: End-to-end API + worker lifecycle tests (submit, track, fail/retry, cancel).

## Repository Layout

```text
.
├── .agents/
│   ├── conversations/       # Milestone handoffs (milestone.md, implementation.md, review.md)
│   └── skills/              # Shared skills for Antigravity and Freebuff (implementor, reviewer)
├── .github/workflows/       # GitHub Actions CI (lint, format, unit tests, compose validation)
├── artifacts/               # Local mounted artifact volume target (logs, patches, reports)
├── docker/                  # Dockerfiles for API and RQ worker
├── docs/                    # PRD, ADRs, threat model, and architecture docs (Milestone 0+)
├── evals/                   # Evaluation and benchmark datasets (Milestone 0, 3, 5, 10)
├── migrations/              # Alembic PostgreSQL schema migrations
├── src/difflore/            # Unified Python package (API, bot, worker, RAG, agent, tools, MCP)
├── tests/                   # unit/, integration/, and e2e/ test suites
├── .env.example             # Environment variable placeholders
├── AGENTS.md                # Project rulebook for coding and reviewing agents
├── MILESTONES.md            # Locked v1 architecture and M00-M10 roadmap
├── alembic.ini              # Alembic migration configuration
├── docker-compose.yml       # Single-command local Compose stack
└── pyproject.toml           # Python package and tooling configuration
```

## Milestone Workflow

1. Implement a milestone using the `implementor` skill and record progress in
   `.agents/conversations/<milestone>/implementation.md`.
2. Independently verify and test using the `reviewer` skill, which records its
   verdict in `.agents/conversations/<milestone>/review.md`.
3. Advance to the next milestone only after `review.md` reaches `Status: APPROVED`.
