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
