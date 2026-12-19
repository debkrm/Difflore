# Difflore

Repository-aware AI engineering assistant combining code-aware hybrid RAG,
approval-gated agent tools, and MCP integration.

> **Current Phase:** Milestone 0 Complete (Product Definition & Safety Boundaries) — see
> [MILESTONES.md](./MILESTONES.md) for the full roadmap and
> [AGENTS.md](./AGENTS.md) for agent behavioral and workflow rules.

## Repository Layout

```text
.
├── .agents/
│   ├── conversations/       # Milestone handoffs (milestone.md, implementation.md, review.md)
│   └── skills/              # Shared skills for Antigravity and Freebuff (implementor, reviewer)
├── artifacts/               # Local mounted artifact volume target (logs, patches, reports)
├── docker/                  # Dockerfiles and Docker Compose definitions (Milestone 1+)
├── docs/                    # PRD, ADRs, threat model, and architecture docs (Milestone 0+)
├── evals/                   # Evaluation and benchmark datasets (Milestone 0, 3, 5, 10)
├── migrations/              # PostgreSQL schema migrations (Milestone 1+)
├── src/difflore/            # Unified Python package (API, bot, worker, RAG, agent, tools, MCP)
├── tests/                   # unit/, integration/, and e2e/ test suites (Milestone 1+)
├── .env.example             # Environment variable placeholders
├── AGENTS.md                # Project rulebook for coding and reviewing agents
├── MILESTONES.md            # Locked v1 architecture and M00-M10 roadmap
└── pyproject.toml           # Python package and tooling configuration
```

## Milestone Workflow

1. Implement a milestone using the `implementor` skill and record progress in
   `.agents/conversations/<milestone>/implementation.md`.
2. Independently verify and test using the `reviewer` skill, which records its
   verdict in `.agents/conversations/<milestone>/review.md`.
3. Advance to the next milestone only after `review.md` reaches `Status: APPROVED`.
