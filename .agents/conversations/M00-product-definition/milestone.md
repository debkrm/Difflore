# Milestone 0 — Product definition and safety boundaries

Source: [MILESTONES.md](../../../MILESTONES.md) (Section 3, Milestone 0)

## Goal

Convert the idea into a measurable, safe first release.

## Scope & Work Items

- Lock the first chat integration to a Discord Gateway bot with slash commands.
- Lock GitHub as the first repository provider.
- Lock the initial language set to Python, JavaScript/TypeScript, Markdown, JSON, and YAML.
- Lock Docker Compose, local model/embedding adapters, Qdrant, PostgreSQL, Redis, RQ, and a mounted artifact volume for the first production milestone.
- Specify command contracts for `/ask`, `/fix`, `/docs`, and `/pr`.
- Define which actions are read-only and which require user approval.
- Document tenant boundaries: user, workspace, repository, branch, and conversation.
- Define success metrics and a small benchmark set of real codebase questions/tasks.
- Establish a threat model for prompt injection in source files, secrets, and unsafe tool calls.

## Deliverables

- Product requirements document (`docs/prd.md`).
- Architecture decision record (`docs/adr/0001-locked-v1-architecture.md`).
- Threat model and tool permission policy (`docs/threat-model.md`).
- Initial evaluation dataset with expected answers or outcomes (`evals/datasets/`).

## Verification Commands

- Verify all Milestone 0 deliverable files exist, contain complete specifications (no unresolved `TODO` stubs), and cross-check every command contract, permission rule, tenant boundary, and exit criterion against `MILESTONES.md`.

## Exit Criteria / Definition of Done

- The team can explain what v1 supports and what it explicitly does not support.
- Every mutating tool has an approval rule and an audit requirement.
- `review.md` records `Status: APPROVED`.
