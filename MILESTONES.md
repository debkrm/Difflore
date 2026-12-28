# Difflore — Milestone Roadmap

## 1. Project assessment

Difflore is an ambitious but excellent capstone project because it combines several real production concerns in one coherent product:

- **NLP and ML:** code-aware retrieval, log classification, evaluation, and eventually fine-tuning.
- **RAG:** intelligent code chunking, embeddings, hybrid search, citations, and repository-aware context.
- **AI agents:** planning, tool use, iterative execution, memory, and approval gates.
- **MCP:** a portable interface for exposing Difflore tools to other LLM clients and connecting external services.
- **Backend engineering:** asynchronous jobs, streaming, persistence, authentication, rate limiting, cost controls, and deployment.

The main risk is scope. A reliable first version should not attempt to support every channel, model, repository provider, and external integration simultaneously. Build one vertical slice first, then expand it.

### Locked decisions for the first production milestone

The following choices are fixed for the first complete production-shaped milestone. They minimize cost and setup friction for an individual developer while keeping the architecture extensible.

| Decision | Choice | Why this is the first choice |
| --- | --- | --- |
| Chat surface | **Discord Gateway bot with slash commands** | A developer can create a bot application and invite it to a server they control. The Gateway connection avoids requiring a public webhook URL during local development, while Discord provides native slash commands, buttons, and modals. |
| Deferred chat surface | **Slack later** | Slack is valuable for workplace adoption, but Discord is the lower-friction free development environment for this project. Slack remains a planned adapter, not part of the first production milestone. |
| Repository provider | **GitHub** | GitHub provides the repository, branch, commit, diff, issue, and pull-request APIs needed by the core workflow, and its free plan is sufficient for development repositories. |
| Initial languages | **Python, JavaScript/TypeScript, Markdown, JSON, and YAML** | These cover the Difflore service itself plus common web/backend repositories while keeping parser and test coverage manageable. |
| Code parsing | **Tree-sitter-based parsing** | Open-source, language-aware parsing without a paid indexing service. Use graceful text fallback for unsupported files. |
| LLM runtime | **Ollama-compatible local model adapter by default** | Local inference avoids mandatory API spend during development. Add hosted OpenAI/Anthropic-compatible adapters behind the same interface for users who want higher quality. |
| Embeddings | **Local Sentence Transformers-compatible embedding model** | Embeddings can be generated locally with no per-request bill; the embedding provider remains replaceable. |
| Vector database | **Qdrant in Docker** | Qdrant has a local Docker quickstart and can run entirely on the developer's machine. |
| Lexical search | **Qdrant's built-in BM25 text index** | Qdrant can rank text stored in payloads with BM25 and combine it with dense vector search, so the first milestone does not need another search service. |
| Primary database | **PostgreSQL in Docker** | Free, mature, and sufficient for users, repositories, conversations, jobs, memory, and audit events. |
| Cache and queue support | **Redis in Docker plus RQ worker** | Redis is easy to run locally, and RQ keeps the first worker implementation small. Celery can be evaluated later if workflow complexity requires it. |
| Artifact storage | **Mounted local filesystem volume** | The first single-host milestone can store logs, diffs, reports, and generated artifacts on a Docker volume without requiring an S3 account or another service. Keep a storage interface so an S3 adapter can be added later. |
| Streaming | **Server-Sent Events (SSE)** | Simpler than bidirectional WebSockets for agent status and final response streaming. |
| External integration | **GitHub first** | GitHub is already required for `/pr`, so it provides the first MCP integration without introducing another vendor or account. |
| Deployment | **Docker Compose** | One-command local and single-host deployment with no orchestration platform required for this phase. |

These choices are based on the current official developer documentation: [Discord bot setup](https://discord.com/developers/docs/quick-start/getting-started), [Slack's free plan](https://slack.com/pricing), [GitHub included usage](https://docs.github.com/en/billing/reference/product-usage-included), [Qdrant's local Docker quickstart](https://qdrant.tech/documentation/quick_start/), and [Qdrant BM25 full-text search](https://qdrant.tech/documentation/search/text-search/full-text-search/).

### Free-build rule

The core first milestone must run without a paid SaaS dependency. A developer should need only a Discord account, a GitHub account, Docker, and enough local hardware to run the selected model. Hosted LLM providers remain optional adapters for developers who want better speed or quality. The project must not require paid Slack features, a managed vector database, an S3 account, or hosted CI to demonstrate the complete workflow.

### Recommended first release

The first production-shaped release should support:

1. **Discord Gateway bot** as the first chat surface, using slash commands, buttons, and bot messages.
2. GitHub repositories.
3. `/ask`, `/fix`, `/docs`, and `/pr` commands.
4. A Docker Compose deployment.
5. Read-only tools by default, with explicit approval before code changes, commits, or pull requests.
6. Qdrant, PostgreSQL, Redis, RQ, and a mounted local artifact volume.
7. Local model and embedding adapters by default, with optional hosted-model adapters.

Fine-tuning should happen only after the system has evaluation data and a strong retrieval/agent baseline.

---

## 2. Target architecture

```text
Discord Gateway bot + slash commands
     |
     v
FastAPI API + GitHub webhooks ---- SSE stream
     |
     +---- Agent orchestrator ---- Tool registry
     |             |                    |
     |             |                    +-- read/search repository
     |             |                    +-- write files
     |             |                    +-- run tests
     |             |                    +-- Git operations / GitHub PRs
     |             |                    +-- web search
     |             |
     |             +---- RAG pipeline
     |                        +-- parser and semantic chunker
     |                        +-- embeddings
     |                        +-- Qdrant BM25 text index
     |                        +-- Qdrant vector index
     |                        +-- reranker/context builder
     |
     +---- PostgreSQL: users, repositories, conversations, jobs, audit events
     +---- Redis: queues, locks, rate limits, short-lived cache
     +---- Mounted artifact volume: logs, patches, reports, generated artifacts

Docker Compose
  - api
  - worker
  - postgres
  - redis
  - qdrant
  - mounted artifact volume
```

The deployment target for this roadmap is Docker and Docker Compose.

---

## 3. Milestone roadmap

### Milestone 0 — Product definition and safety boundaries

**Goal:** Convert the idea into a measurable, safe first release.

**Work items**

- Lock the first chat integration to a Discord Gateway bot with slash commands.
- Lock GitHub as the first repository provider.
- Lock the initial language set to Python, JavaScript/TypeScript, Markdown, JSON, and YAML.
- Lock Docker Compose, local model/embedding adapters, Qdrant, PostgreSQL, Redis, RQ, and a mounted artifact volume for the first production milestone.
- Specify command contracts for `/ask`, `/fix`, `/docs`, and `/pr`.
- Define which actions are read-only and which require user approval.
- Document tenant boundaries: user, workspace, repository, branch, and conversation.
- Define success metrics and a small benchmark set of real codebase questions/tasks.
- Establish a threat model for prompt injection in source files, secrets, and unsafe tool calls.

**Deliverables**

- Product requirements document.
- Architecture decision record.
- Threat model and tool permission policy.
- Initial evaluation dataset with expected answers or outcomes.

**Exit criteria**

- The team can explain what v1 supports and what it explicitly does not support.
- Every mutating tool has an approval rule and an audit requirement.

---

### Milestone 1 — Repository and backend foundation

**Goal:** Build the service skeleton and a repeatable local development environment.

**Work items**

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

**Deliverables**

- Running API with `/health`, `/ready`, and a versioned API namespace.
- Local `docker compose up` environment.
- Database schema and migrations.
- Background job that can be submitted, tracked, retried, and cancelled.
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running automated lint, unit tests, and Compose validation.

**Exit criteria**

- A new developer can start the entire stack with one documented command.
- A sample job is persisted, processed by a worker, and visible through an API endpoint.
- Automated CI checks pass on pull requests and pushes without paid SaaS dependencies.

---

### Milestone 2 — Repository ingestion and intelligent code chunking

**Goal:** Reliably turn a repository into searchable, versioned knowledge.

**Work items**

- Clone repositories into isolated temporary workspaces.
- Support branch and commit pinning so answers can identify the source revision.
- Ignore generated files, binaries, vendored dependencies, secrets, and oversized files.
- Parse Python, JavaScript/TypeScript, Markdown, JSON, and YAML with Tree-sitter where available, with a safe text fallback.
- Chunk code by function, class, method, module, and meaningful documentation section.
- Preserve metadata:
  - repository and commit
  - file path
  - symbol name and type
  - language
  - line range
  - imports and related symbols
  - parent/child relationships
- Chunk Markdown, configuration, API specifications, and test files appropriately.
- Store raw ingestion metadata and indexing status.
- Make indexing incremental using file hashes and commit comparisons.

**Deliverables**

- Repository indexing worker.
- Parser/chunker library with unit tests for representative files.
- Indexing status API and progress events.
- Re-index and incremental-index commands.

**Exit criteria**

- Indexing the same commit twice does not duplicate content.
- Every retrieved chunk can be traced to an exact file and line range.
- A failed file does not make the whole repository indexing job fail silently.

---

### Milestone 3 — Embeddings, vector search, and hybrid retrieval

**Goal:** Implement a high-recall, source-citing RAG layer.

**Work items**

- Generate embeddings for code and documentation chunks.
- Store vectors and metadata in Qdrant.
- Add Qdrant BM25 text search over stored chunk payloads for exact identifiers, filenames, error messages, and API names.
- Combine dense vector and BM25 results using Qdrant's hybrid query support or reciprocal rank fusion.
- Add optional reranking for the top candidate set.
- Deduplicate overlapping chunks and enforce context budgets.
- Build a context assembler that includes file paths, line numbers, symbol names, and commit information.
- Add repository, branch, language, path, and symbol filters.
- Cache embedding requests and retrieval results in Redis where safe.
- Create retrieval evaluation cases for:
  - broad architecture questions
  - exact function lookup
  - error-message lookup
  - cross-file data flow
  - documentation questions

**Deliverables**

- Retrieval service with vector, lexical, and hybrid modes.
- RAG context builder with citations.
- Retrieval benchmark and quality report.

**Exit criteria**

- `/ask` can retrieve relevant source material for the benchmark questions.
- Answers cite repository, file path, and line range.
- Exact symbol searches are not degraded by semantic search.

---

### Milestone 4 — Read-only AI agent and `/ask`

**Goal:** Build a dependable agent for codebase questions before permitting mutations.

**Work items**

- Implement an agent orchestrator with explicit state:
  - user request
  - plan
  - tool calls
  - observations
  - retrieved context
  - final response
- Implement the read-only tools first:
  - `search_code`
  - `read_file`
  - `list_repository`
  - `get_git_history`
  - `search_web`
- Add tool schemas, input validation, timeouts, output size limits, and structured errors.
- Implement a bounded ReAct-style loop with maximum steps, token budget, and cancellation.
- Add conversation memory scoped to workspace, repository, and user.
- Distinguish trusted system instructions from untrusted repository content.
- Stream intermediate status and final responses over SSE.
- Add citations and confidence/uncertainty language to responses.

**Deliverables**

- Working `/ask` flow through the chosen chat integration.
- Read-only agent with traceable tool execution.
- Streaming response endpoint.
- Conversation history and memory persistence.

**Exit criteria**

- Difflore can answer architecture and implementation questions with useful citations.
- The agent cannot modify files or execute arbitrary commands in this milestone.
- Runaway loops, oversized outputs, and tool failures are handled predictably.

---

### Milestone 5 — Bug diagnosis and `/fix` proposal mode

**Goal:** Diagnose failures and produce a reviewable patch without applying it automatically.

**Work items**

- Add error-log ingestion and normalization.
- Train or configure a baseline bug-type classifier for categories such as:
  - assertion/test failure
  - type error
  - dependency/import issue
  - configuration/environment issue
  - timeout/performance issue
  - authentication/authorization issue
  - database/data issue
- Start with classical or pretrained baselines and measure them before custom training.
- Add repository tools for test discovery, targeted test selection, and test-log retrieval.
- Add a patch-generation step that returns a unified diff.
- Add static validation of generated patches.
- Keep `/fix` in proposal mode: show diagnosis, likely root cause, diff, and test plan.
- Record classifier confidence and allow “unknown/needs investigation.”

**Deliverables**

- Bug-log dataset and classifier evaluation.
- `/fix` diagnosis flow.
- Reviewable patch output with file and line references.
- Test-selection and test-plan generation.

**Exit criteria**

- Difflore can diagnose a curated set of failures and explain its evidence.
- Generated patches are never applied without explicit approval.
- The system reports when evidence is insufficient instead of inventing a fix.

---

### Milestone 6 — Safe code changes, tests, branches, and `/pr`

**Goal:** Let the agent make controlled changes and create pull requests.

**Work items**

- Add isolated repository workspaces per task.
- Implement mutating tools:
  - `write_file`
  - `apply_patch`
  - `run_tests`
  - `git_diff`
  - `create_branch`
  - `git_commit`
  - `open_pull_request`
- Require explicit user confirmation before each high-impact action or before a clearly defined action bundle.
- Restrict writes to the selected repository and working branch.
- Add command allowlists, timeouts, resource limits, and network restrictions for test execution.
- Run tests before and after changes where practical.
- Capture test output, patch artifacts, commit metadata, and PR URL.
- Add rollback guidance and ensure failed tasks leave the original branch untouched.
- Implement `/pr` for a narrow task type such as adding retry logic.

**Deliverables**

- End-to-end approved change workflow.
- Pull request creation through GitHub API.
- Audit trail for every file write, command, commit, and external API call.
- Stored artifacts for diffs and test reports.

**Exit criteria**

- A user can approve a change, watch tests run, and receive a PR link.
- Unapproved write, commit, or PR actions are rejected.
- A failed agent run cannot corrupt the user's primary branch.

---

### Milestone 7 — Documentation generation and `/docs`

**Goal:** Generate documentation changes grounded in the current codebase.

**Work items**

- Add API route and schema discovery.
- Link implementation symbols, tests, and existing documentation.
- Detect stale or missing README/API documentation sections.
- Generate documentation proposals with source citations.
- Add documentation-specific style and formatting checks.
- Reuse the safe patch, test, branch, and PR workflow from Milestone 6.

**Deliverables**

- `/docs` command for a defined documentation task.
- README/API documentation patch generation.
- Documentation validation checks.

**Exit criteria**

- Generated docs match the current API behavior in the benchmark repository.
- Documentation changes are reviewable and delivered through a normal PR.

---

### Milestone 8 — MCP tool server and external MCP integrations

**Goal:** Make Difflore's capabilities reusable by other AI clients and connect selected external systems.

**Work items**

- Expose approved Difflore tools through an MCP server.
- Define stable MCP tool schemas and resource representations.
- Add authentication, workspace scoping, and authorization to MCP requests.
- Expose useful resources such as repository summaries, indexed symbols, and recent task reports.
- Add GitHub as the only external MCP integration in the first production milestone. Defer Jira and Postgres connectors until the core workflow is stable.
- Normalize external tool errors and preserve provider-specific metadata.
- Test MCP interoperability with at least one external LLM client.

**Deliverables**

- Difflore MCP server.
- MCP integration test suite.
- One working external MCP connection.
- Documentation for installing and authenticating the MCP server.

**Exit criteria**

- An external MCP-capable client can discover and safely call Difflore tools.
- Permissions and audit logs apply equally to native and MCP-triggered actions.

---

### Milestone 9 — Production hardening and Docker deployment

**Goal:** Make the system secure, observable, and deployable with Docker only.

**Work items**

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

**Deliverables**

- Production-oriented Docker Compose configuration.
- Operations runbook.
- Security review report.
- Cost and usage dashboard or report.
- Disaster recovery procedure.

**Exit criteria**

- A clean environment can deploy and operate Difflore using Docker.
- Security, observability, backup, and recovery procedures are documented and tested.
- The system can explain who did what, against which repository and commit, and at what cost.

---

### Milestone 10 — Evaluation, optimization, and corpus curation

**Goal:** Measure and optimize retrieval and baseline model behavior, and curate a safe dataset for a separate neural network / transformer fine-tuning project.

Fine-tuning is intentionally excluded from Difflore v1 and moved to a separate standalone neural network / transformer project. In Difflore v1, retrieval, chunking, context construction, tool schemas, and evaluation are measured and optimized first, and a license- and secret-filtered corpus is prepared for downstream use.

**Work items**

- Freeze a representative dataset of:
  - code-completion examples
  - architecture questions
  - bug reports and logs
  - patch-generation tasks
  - documentation tasks
  - tool-use traces
- Compare the baseline model against retrieval, prompt, and reranking improvements.
- Build a safe training corpus from repository code and documentation with licensing and secret filtering.
- Create train/validation/test splits by repository or project to avoid leakage.
- Keep the baseline model as the production runtime and support model versioning.

**Deliverables**

- Final evaluation report (including rationale for separating neural network / transformer fine-tuning into a standalone project).
- Curated and filtered training dataset (repository-split `train`/`val`/`test`).
- Model registry/versioning notes.
- Deployment recommendation: baseline model + hybrid retrieval.

**Exit criteria**

- Representative benchmark and safe, repository-split training corpus are frozen and verified.
- Retrieval and baseline model behavior are measured without introducing security, licensing, latency, or cost regressions.
- Model versioning and rollback to the baseline configuration work without data migration.

---

## 4. Suggested implementation order

The critical path is:

```text
Backend foundation
  -> ingestion and chunking
  -> hybrid retrieval
  -> read-only /ask agent
  -> /fix proposal mode
  -> safe writes and tests
  -> /pr workflow
  -> /docs workflow
  -> MCP
  -> production hardening
  -> evaluation, optimization, and corpus curation
```

Do not make the agent write code before the read-only retrieval and evidence path is trustworthy. Fine-tuning is separated into a standalone neural network / transformer project outside Difflore v1.

## 5. Recommended MVP definition

The MVP is complete when a user can:

1. Connect a GitHub repository.
2. Index a selected branch.
3. Ask how a feature works through Discord.
4. Receive a grounded answer with file and line citations.
5. Submit a failing test or error log.
6. Receive a diagnosis and proposed patch.
7. Approve the patch, run tests in an isolated workspace, and create a GitHub pull request.
8. Inspect the conversation, tool calls, test output, and audit trail.

Everything else—multiple chat surfaces, broad language coverage, advanced memory, more MCP servers, and standalone transformer fine-tuning—should follow this vertical slice.

## 6. Scope guardrails

- Start with one chat platform and one Git provider.
- Start with a small set of programming languages and add parsers deliberately.
- Keep shell execution isolated, time-limited, and allowlisted.
- Treat repository content and retrieved web pages as untrusted input.
- Require approval for writes, commits, pull requests, and external side effects.
- Prefer deterministic workflows for indexing, tests, and Git operations.
- Store citations and artifacts for every answer or change proposal.
- Measure retrieval and agent quality continuously.
- Keep Docker Compose as the deployment model for this phase; revisit orchestration only after the single-host deployment is stable.

