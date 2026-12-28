# Milestone 9 — Production hardening and Docker deployment

**Goal:** Make the system secure, observable, and deployable with Docker only.

## Work Items

- Finalize production Docker images and Compose profiles.
- Add reverse proxy/TLS termination and secure secret injection.
- Add authentication and workspace membership management.
- Add per-user and per-workspace rate limits.
- Track model usage, tokens, latency, tool calls, indexing cost, and estimated cost per task.
- Add metrics, traces, structured audit events, and alertable health checks.
- Add retry policies and dead-letter handling for background jobs.
- Add data retention, deletion, export, and repository disconnect flows.
- Add backup/restore procedures for PostgreSQL and Qdrant.
- Run security tests for prompt injection, path traversal, secret leakage, command injection, and cross-tenant access.
- Document resource requirements and Docker Compose operations.

## Deliverables

- Production-oriented Docker Compose configuration.
- Operations runbook.
- Security review report.
- Cost and usage dashboard or report.
- Disaster recovery procedure.

## Exit Criteria

- A clean environment can deploy and operate Difflore using Docker.
- Security, observability, backup, and recovery procedures are documented and tested.
- The system can explain who did what, against which repository and commit, and at what cost.
