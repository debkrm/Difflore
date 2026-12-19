# Milestone 1 — Repository and backend foundation

Source: [MILESTONES.md](../../../MILESTONES.md) (Section 3, Milestone 1)

## Goal

Build the service skeleton and a repeatable local development environment.

## Scope & Work Items

- Create the FastAPI application with versioned API routes.
- Add configuration management for model, database, GitHub, chat, and storage credentials.
- Create PostgreSQL migrations and core models:
  - users and workspaces
  - repositories and branches
  - conversations and messages
  - indexing jobs
  - tool executions and audit events
- Add Redis for caching, distributed locks, rate limiting, and job coordination.
- Add an asynchronous RQ worker.
- Create Dockerfiles and a Docker Compose setup for API, worker, PostgreSQL, Redis, Qdrant, and a mounted artifact volume.
- Add structured logging, health checks, request IDs, and basic error handling.
- Set up unit, integration, and end-to-end test conventions.
- Add a GitHub Actions CI workflow for automated lint/format checks, unit tests, and Docker Compose config validation on pull requests and pushes.

## Deliverables

- Running API with `/health`, `/ready`, and a versioned API namespace.
- Local `docker compose up` environment.
- Database schema and migrations.
- Background job that can be submitted, tracked, retried, and cancelled.
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running automated lint, unit tests, and Compose validation.

## Verification Commands

- `ruff check src tests` and `ruff format --check src tests`
- `pytest tests/unit`
- `docker compose config -q`
- Integration / end-to-end tests verifying DB migrations, Redis primitives, and sample job lifecycle via API + worker.

## Exit Criteria / Definition of Done

- A new developer can start the entire stack with one documented command.
- A sample job is persisted, processed by a worker, and visible through an API endpoint.
- Automated CI checks pass on pull requests and pushes without paid SaaS dependencies.
- `review.md` records `Status: APPROVED`.
