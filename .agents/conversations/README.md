# Milestone Agent Conversations

This folder coordinates handoffs between the **Implementor** and **Reviewer**
skills across all Difflore milestones defined in [MILESTONES.md](../../MILESTONES.md).

## Directory Convention

Each milestone uses its own folder named `M<NN>-<slug>`:

| Milestone | Folder Name |
| --- | --- |
| Milestone 0 — Product definition and safety boundaries | `M00-product-definition` |
| Milestone 1 — Repository and backend foundation | `M01-backend-foundation` |
| Milestone 2 — Repository ingestion and intelligent code chunking | `M02-ingestion-chunking` |
| Milestone 3 — Embeddings, vector search, and hybrid retrieval | `M03-hybrid-retrieval` |
| Milestone 4 — Read-only AI agent and `/ask` | `M04-readonly-ask-agent` |
| Milestone 5 — Bug diagnosis and `/fix` proposal mode | `M05-bug-diagnosis-fix` |
| Milestone 6 — Safe code changes, tests, branches, and `/pr` | `M06-safe-changes-pr` |
| Milestone 7 — Documentation generation and `/docs` | `M07-docs-generation` |
| Milestone 8 — MCP tool server and external MCP integrations | `M08-mcp-server` |
| Milestone 9 — Production hardening and Docker deployment | `M09-production-hardening` |
| Milestone 10 — Evaluation, optimization, and corpus curation | `M10-evaluation-finetuning` |

## Files Inside Each Milestone Folder

1. `milestone.md` — Scope, deliverables, acceptance criteria, commands, and definition of done (sourced from `MILESTONES.md`).
2. `implementation.md` — Append-only progress and completion reports written by the `implementor` skill (`## Implementation Round N`).
3. `review.md` — Append-only verification results, findings, and verdict written solely by the `reviewer` skill (`## Review Round N`).

## Rules

- `implementor` never edits `review.md` or self-approves a milestone.
- `reviewer` never edits source code, tests, configs, docs, `milestone.md`, or `implementation.md` — it only reads, runs checks/tests, and appends to `review.md`.
- A milestone passes only when the latest round in `review.md` has `Status: APPROVED`.
