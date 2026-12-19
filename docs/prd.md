# Difflore — Product Requirements Document (PRD)

> **Status:** Stub (To be completed in Milestone 0 — Product definition and safety boundaries).
> See [MILESTONES.md](../MILESTONES.md) for locked v1 decisions and Milestone 0 deliverables.

## 1. Product Goal and Scope (v1)

- TODO (Milestone 0): Define what v1 supports and explicitly what v1 defers/excludes (e.g., Slack, Jira, Postgres MCP, fine-tuning).

## 2. Locked Surfaces and Languages

- **Chat Surface:** Discord Gateway bot with slash commands, buttons, and modals.
- **Repository Provider:** GitHub.
- **Supported Languages:** Python, JavaScript/TypeScript, Markdown, JSON, YAML (text fallback for others).

## 3. Command Contracts

- `/ask` — TODO: Inputs, flags, read-only behavior, citation format, latency/error contracts.
- `/fix` — TODO: Inputs (error logs/tests), proposal-mode output, unified diff, confidence & fallback.
- `/docs` — TODO: Inputs, documentation target discovery, citation & PR flow.
- `/pr` — TODO: Inputs, approval gate, isolated test run, branch/commit/PR outputs.

## 4. Tenant and Isolation Boundaries

- TODO: Define isolation rules across `user`, `workspace`, `repository`, `branch`, and `conversation`.

## 5. Success Metrics

- TODO: Define measurable retrieval, citation, diagnosis, and safety exit criteria for v1.
