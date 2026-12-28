# Difflore — Product Requirements Document (PRD)

> **Status:** Approved Target Specification (Milestone 0 — Product Definition and Safety Boundaries)
> **Source Roadmap:** [MILESTONES.md](../MILESTONES.md) | **Architecture Decision:** [ADR-0001](./adr/0001-locked-v1-architecture.md) | **Security Policy:** [Threat Model](./threat-model.md)

---

## 1. Product Goal and Scope (v1)

Difflore is a repository-aware AI engineering assistant that combines code-aware hybrid retrieval (RAG), approval-gated agent tools, and Model Context Protocol (MCP) interoperability to help individual developers and small teams understand codebases, diagnose failures, update documentation, and ship reviewed pull requests from a single self-hosted Docker Compose stack.

### 1.1 Supported in v1

- **Chat Surface:** Discord Gateway bot supporting slash commands (`/ask`, `/fix`, `/docs`, `/pr`), interactive approval buttons, and modals.
- **Repository Provider:** GitHub (repository cloning, branch and commit pinning, unified diffs, branch creation, commits, pull requests, and webhooks).
- **Languages & Parsing:** Tree-sitter parsing for **Python**, **JavaScript/TypeScript**, **Markdown**, **JSON**, and **YAML**, with a graceful plain-text fallback for unsupported text files. Generated files, binaries, vendored dependencies, secrets, and oversized files are excluded during ingestion.
- **Free-Build Local Stack:**
  - **LLM Runtime:** Ollama-compatible local model adapter by default (optional hosted OpenAI/Anthropic-compatible adapters behind the same interface).
  - **Embeddings:** Local Sentence Transformers-compatible embedding adapter by default (replaceable interface).
  - **Retrieval & Storage:** Qdrant (dense vectors + built-in BM25 lexical text index), PostgreSQL (primary metadata & audit store), Redis + RQ worker (queues, distributed locks, rate limits, safe caching), and a mounted local filesystem volume for artifacts (logs, patches, reports).
  - **API & Streaming:** FastAPI with versioned endpoints and Server-Sent Events (SSE) for real-time agent status and response streaming.
  - **MCP Integration:** Difflore MCP server plus GitHub as the sole external MCP connector.
  - **Deployment:** Single-host Docker Compose (`api`, `worker`, `postgres`, `redis`, `qdrant`, mounted artifact volume).
- **Safety Posture:** Read-only tools by default; explicit user approval, isolated per-task workspaces, command allowlists/timeouts, and complete audit logging for every mutating or external side-effect action.

### 1.2 Explicitly Deferred / Excluded in v1

- **Additional Chat Surfaces:** Slack, Microsoft Teams, or web-chat UI (Slack remains a planned future adapter, not in v1).
- **Additional Git Providers:** GitLab, Bitbucket, Azure DevOps, or self-hosted Gitea.
- **Additional External MCP Connectors:** Jira, Linear, Confluence, Slack, and Postgres MCP servers.
- **Mandatory Paid SaaS Dependencies:** Managed vector databases, S3-compatible object storage as a hard requirement (keep storage interface abstract for future S3 adapter), paid LLM APIs, or hosted CI/CD runners to run the core workflow.
- **Model Fine-Tuning:** Excluded from Difflore v1 and separated into a standalone neural network / transformer project; Difflore v1 delivers evaluation baselines and a safe, repository-split training corpus in Milestone 10.
- **Autonomous Unapproved Mutations:** No automatic code edits, commits, test executions with side effects, or PR creations without explicit user approval.
- **Multi-Host Orchestration:** Kubernetes, Helm charts, or multi-region clustering (revisited only after single-host Docker Compose is stable).

---

## 2. Locked Surfaces and Languages

| Component | v1 Locked Choice | Notes |
| --- | --- | --- |
| Chat integration | Discord Gateway bot + slash commands | Avoids public webhook requirement during local development; provides native buttons/modals for approval gates. |
| Repository provider | GitHub | Covers repo metadata, branch/commit pinning, diffs, commits, and PR APIs on free tier. |
| Primary languages | Python, JavaScript/TypeScript, Markdown, JSON, YAML | Parsed via Tree-sitter; unsupported text files fall back to bounded plain-text chunking. |
| Default inference | Ollama-compatible LLM + Sentence Transformers embeddings | Zero mandatory API cost; hosted adapters are opt-in via shared interfaces. |
| Deployment target | Docker Compose | One-command local and single-host startup (`api`, `worker`, `postgres`, `redis`, `qdrant`). |

---

## 3. Command Contracts

All slash commands execute inside a bounded agent/workflow loop with workspace authentication, request IDs, structured audit events, and SSE status streaming. Every source citation MUST follow the canonical format:
`[<owner>/<repo>@<short_sha>:<file_path>#L<start>-L<end>]`.

### 3.1 `/ask` — Read-Only Codebase Q&A

- **Mode:** Strictly read-only (no file writes, no shell execution, no Git mutations).
- **Inputs:**
  - `question` (string, required): Architecture, symbol, data-flow, error-message, or documentation question.
  - `repository` (string, optional if workspace has a single/default bound repo): `owner/name`.
  - `branch` (string, optional; defaults to repository default branch): Target branch pinned to latest indexed `commit_sha`.
  - `path_filter` (string, optional): Restrict retrieval to a directory or file prefix.
- **Behavior & Tools Permitted:**
  - Uses hybrid retrieval (Qdrant dense vector + BM25 lexical search + optional reranking) scoped to `(workspace_id, repository_id, branch)`.
  - Agent may call read-only tools only: `search_code`, `read_file`, `list_repository`, `get_git_history`, `search_web`.
  - Bounded ReAct loop with configurable `max_steps`, `token_budget`, and user cancellation.
- **Output Contract:**
  - Streamed intermediate status events over SSE (`retrieving`, `reading`, `synthesizing`) and final Discord reply.
  - Grounded explanation with exact `[owner/repo@sha:path#Lstart-Lend]` citations and pinned commit SHA.
  - Explicit confidence/uncertainty note when evidence is partial or ambiguous.
- **Error & Fallback Contracts:**
  - Unindexed repository/branch -> return actionable error instructing user to index first.
  - No matching evidence -> explicitly state that insufficient evidence was found; never fabricate symbols, file paths, or line numbers.
  - Step/token budget exceeded -> return partial grounded findings clearly marked as incomplete.

### 3.2 `/fix` — Bug Diagnosis & Proposal Mode

- **Mode:** Proposal-only (read-only analysis + non-applied unified diff generation). Never modifies the repository automatically.
- **Inputs:**
  - `error_input` (string, required): Stack trace, failing test output, error log, or bug description.
  - `repository` (string, optional if default bound): `owner/name`.
  - `branch` (string, optional; defaults to repository default branch).
  - `test_target` (string, optional): Specific test file or test case name to focus diagnosis.
- **Behavior & Tools Permitted:**
  - Normalizes error logs and classifies bug category (`assertion/test failure`, `type error`, `dependency/import issue`, `configuration/environment issue`, `timeout/performance issue`, `authentication/authorization issue`, `database/data issue`, or `unknown/needs investigation`) with classifier confidence.
  - Uses read-only retrieval, test discovery, and targeted read-only inspection (`search_code`, `read_file`, `list_repository`, `get_git_history`).
  - Generates a proposed unified diff and runs static validation (syntax/patch applicability check) against the pinned commit.
- **Output Contract:**
  - Structured diagnosis card: bug category + confidence, root-cause explanation with citations, proposed unified diff (stored as an artifact and previewed), and recommended test plan.
  - Optional interactive Discord button (`Approve & Run /pr`) that transitions into the Milestone 6 approval-gated execution workflow once available.
- **Error & Fallback Contracts:**
  - Insufficient evidence or low classifier confidence -> report `unknown/needs investigation` with missing evidence checklist instead of inventing a speculative patch.
  - Unapplicable/invalid generated diff -> discard invalid patch, report validation failure, and present root-cause findings only.

### 3.3 `/docs` — Grounded Documentation Generation

- **Mode:** Proposal + approval-gated PR delivery (reuses `/pr` safety pipeline for writes, branch creation, commits, and PRs).
- **Inputs:**
  - `target` (string, required): Documentation scope (e.g., `README`, `api-reference`, or specific module/file path).
  - `repository` (string, optional if default bound): `owner/name`.
  - `branch` (string, optional; defaults to repository default branch).
  - `instructions` (string, optional): Specific sections or audience focus.
- **Behavior & Tools Permitted:**
  - Discovers API routes, schemas, public symbols, tests, and existing documentation; detects stale or missing sections.
  - Generates documentation diff grounded in current implementation symbols with source citations and runs doc-specific formatting/link validation checks.
  - Presents proposed documentation diff for explicit user approval before writing to an isolated branch or opening a PR.
- **Output Contract:**
  - Summary of detected documentation gaps, cited implementation references, generated diff preview/artifact, validation check status, and approval prompt (or PR URL after approval).
- **Error & Fallback Contracts:**
  - Target symbols/routes not found in indexed commit -> fail safely with exact missing path/symbol details.
  - Rejected approval -> no branch, commit, or PR created; artifacts remain audit-logged as `rejected`.

### 3.4 `/pr` — Approval-Gated Controlled Code Change & Pull Request

- **Mode:** Mutating & external side-effect workflow with mandatory explicit user approval and isolated per-task workspace.
- **Inputs:**
  - `task` (string, required): Narrow, well-scoped change specification (e.g., "add retry logic to client X") or reference to an approved `/fix` or `/docs` proposal ID.
  - `repository` (string, required if no default): `owner/name`.
  - `base_branch` (string, optional; defaults to repo default branch): Protected read-only base for the PR.
- **Behavior & Tools Permitted:**
  - Provisions an isolated temporary repository workspace checked out to a new task branch (`difflore/<task-id>-<slug>`). Base branch is never modified directly.
  - Proposes an explicit action bundle / patch plan and pauses at an **Approval Gate** (Discord button + confirmation summary showing target repo, branch, files to touch, and commands to run).
  - Only after explicit user confirmation from an authorized workspace member may the agent invoke mutating tools: `write_file`, `apply_patch`, `run_tests` (allowlisted, time-limited, network-restricted), `git_diff`, `create_branch`, `git_commit`, `open_pull_request`.
  - Runs pre-change and post-change tests where practical inside the isolated workspace.
- **Output Contract:**
  - Persists artifacts on the mounted volume: unified diff, pre/post test logs, commit SHA, and audit log IDs.
  - Returns PR URL, branch name, test summary, and rollback instructions (`git revert` / close PR / delete task branch).
- **Error & Fallback Contracts:**
  - Unapproved action or approval timeout -> immediately abort mutation; reject tool calls and record audit event (`denied` or `expired`).
  - Test failure or tool error -> halt before `git_commit` / `open_pull_request` (unless user explicitly requests draft/WIP inspection), preserve error artifacts, discard or isolate failed workspace, and guarantee base branch remains untouched.

---

## 4. Tenant and Isolation Boundaries

Difflore enforces strict hierarchical scoping across all persistence layers (PostgreSQL, Redis keys, Qdrant payload filters, filesystem workspaces, and artifact directories):

| Boundary Level | Identifier | Isolation & Access Rules |
| --- | --- | --- |
| **User** | `user_id` | Authenticated Discord user mapped to internal user record. Every command, approval button click, and audit log entry records the acting `user_id`. Users may only access workspaces where they hold an active membership. |
| **Workspace** | `workspace_id` | Top-level tenant boundary. Owns GitHub bindings, connected repositories, rate limits, usage budgets, and audit logs. Cross-workspace queries, retrieval, memory sharing, or artifact reads are strictly forbidden. |
| **Repository** | `repository_id` | Belongs to exactly one `workspace_id` and maps to a specific GitHub `owner/name`. Qdrant collection/payload filters, indexing jobs, and isolated task workspaces are scoped by `(workspace_id, repository_id)`. |
| **Branch** | `branch` + `commit_sha` | Separates indexed revisions and isolates mutations. Answers pin to a specific indexed `commit_sha` on the selected `branch`. Protected/base branches cannot be committed to directly; `/pr` and `/docs` always create an isolated task branch. |
| **Conversation** | `conversation_id` | Scoped to `(workspace_id, repository_id, user_id, channel_or_thread_id)`. Conversation history, agent scratchpads, and pending approval tokens are bound to the owning conversation and cannot be triggered or read by unauthorized users or other conversations. |

---

## 5. Success Metrics and v1 Exit Criteria

Milestone 0 is complete when all specifications are approved; v1 overall release readiness is measured against the benchmark dataset in [evals/datasets/](../evals/datasets/m00_baseline_benchmark.json) and the following quantitative/qualitative thresholds:

1. **Scope Clarity:** Every team member and agent can verify what v1 supports (Discord, GitHub, 5 Tree-sitter languages + fallback, Docker Compose free-build stack) vs. what is deferred (Slack, other Git hosts, Jira/Postgres MCP, fine-tuning).
2. **Citation & Grounding Accuracy (`/ask`):**
   - 100% of cited file paths, symbols, and line ranges in benchmark answers exist at the pinned `commit_sha` (zero hallucinated citations).
   - >= 85% pass rate on the initial M00 `/ask` benchmark subset (architecture, exact symbol lookup, error lookup, data flow, docs questions) once M03–M04 are implemented.
   - 100% appropriate abstention ("insufficient evidence") on unanswerable/out-of-repo benchmark prompts.
3. **Diagnosis Accuracy & Proposal Safety (`/fix`):**
   - Baseline bug-type classification accuracy measured and documented before any custom tuning; `unknown/needs investigation` triggered when evidence is insufficient.
   - 0% unapproved file mutations or command executions across all `/fix` runs.
4. **Mutation Safety & Audit Completeness (`/pr`, `/docs`):**
   - 100% of mutating tool calls (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request`) blocked unless preceded by an explicit, verified user approval record.
   - 100% of mutating actions produce persisted audit events (`user_id`, `workspace_id`, `repository_id`, `branch`, `commit_sha`, `tool_name`, `approval_id`, `outcome`) and stored diff/test artifacts.
   - 0% primary/base branch corruption on failed or rejected runs.
5. **Free-Build Reproducibility:**
   - Complete local stack starts from a clean checkout via a single documented `docker compose up` workflow using Ollama + Sentence Transformers defaults with zero paid SaaS dependencies.
