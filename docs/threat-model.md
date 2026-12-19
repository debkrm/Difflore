# Difflore — Threat Model and Tool Permission Policy

> **Status:** Approved Target Policy (Milestone 0 — Product Definition and Safety Boundaries)
> **Source:** [MILESTONES.md](../MILESTONES.md) (Milestone 0 & Section 6) | [AGENTS.md](../AGENTS.md) (Section 6) | [PRD](./prd.md)

---

## 1. Trust Boundaries

Difflore separates **trusted control context** from **untrusted external or repository data** at every stage of ingestion, retrieval, prompt construction, tool dispatch, and MCP execution:

- **Trusted Context:**
  - System prompts, tool schemas, and policy rules authored by Difflore.
  - Verified user identity, workspace memberships, repository bindings, and signed approval records stored in PostgreSQL.
  - Deterministic configuration and allowlists controlled by the workspace/host administrator.
- **Untrusted Data (Never Treated as Instructions):**
  - Indexed repository source files, comments, docstrings, Markdown/README files, JSON/YAML configs, and commit messages.
  - User-supplied error logs, stack traces, and test outputs passed to `/fix`.
  - Retrieved web pages (`search_web`) and third-party GitHub/MCP responses (issue bodies, PR comments, filenames).

**Core Rule:** Untrusted content MUST always be wrapped in explicit data-only delimiters inside LLM prompts and MUST NEVER override system instructions, relax permission checks, or trigger mutating tools without explicit user approval.

---

## 2. Threat Scenarios & Mitigations

| Threat ID | Scenario | Attack Vector / Risk | Mandatory Mitigation |
| --- | --- | --- | --- |
| **TM-01** | **Prompt Injection in Source Files, Logs, or Web Results** | Malicious instructions embedded in code comments, READMEs, stack traces, or web pages attempt to exfiltrate secrets, run arbitrary commands, or alter patches. | 1. Wrap all retrieved chunks, logs, and web snippets in untrusted-data framing.<br>2. Enforce read-only tools by default in `/ask` and `/fix`.<br>3. Require explicit user approval over the exact proposed diff/commands before any mutation.<br>4. Test against prompt-injection eval cases. |
| **TM-02** | **Secret Leakage (`.env`, API tokens, repo secrets)** | Indexing `.env` files or printing tokens from logs/code into Qdrant, LLM context, SSE streams, Discord messages, or artifacts. | 1. Ingestion ignore rules skip `.env*`, private keys (`*.pem`, `*.key`), credential files, and high-entropy secret patterns.<br>2. Redact known secret patterns before storing logs/artifacts or returning responses.<br>3. Keep `.env.example` placeholder-only; never log runtime credentials in audit events. |
| **TM-03** | **Path Traversal & Workspace Escape** | Crafted file paths (`../../etc/passwd`, symlinks pointing outside workspace, `.git/hooks` writes) escape the repository sandbox. | 1. Canonicalize all paths (`realpath`) and verify containment inside the assigned isolated workspace root.<br>2. Block symlinks resolving outside the workspace and disallow writes to `.git/` internals.<br>3. Enforce strict path validation on both read and write tools. |
| **TM-04** | **Unsafe Tool Calls & Command Injection** | Arbitrary shell execution (`sh -c`, chained commands, curl exfiltration, resource exhaustion) via `run_tests` or malformed tool arguments. | 1. No general-purpose shell tool exists in v1.<br>2. `run_tests` executes allowlisted test runners using argument arrays (never `shell=True`).<br>3. Enforce strict CPU/memory/wall-clock timeouts, output byte caps, and disabled/restricted network access during test runs. |
| **TM-05** | **Cross-Tenant Data Access** | A user queries or triggers actions against another `workspace`, `repository`, `branch`, or `conversation`. | 1. Enforce `(workspace_id, repository_id)` filters in PostgreSQL, Qdrant queries, Redis keys, and artifact paths.<br>2. Verify workspace membership on every API, Discord, and MCP request.<br>3. Bind approval tokens to `(workspace_id, conversation_id, repository_id, approving_user_id)`. |
| **TM-06** | **Primary Branch Corruption / Unapproved Mutations** | Agent commits broken code directly to `main`, leaves dirty working trees, or opens PRs without user review. | 1. Base/primary branches are read-only.<br>2. `/pr` and `/docs` operate only inside isolated per-task workspaces on a new task branch.<br>3. Every mutating tool fails closed if `approval_id` is missing, expired, mismatched, or denied. |

---

## 3. Tool Permission Policy

Every tool registered in Difflore belongs to one of two policy classes: **Read-Only** or **Mutating / Side-Effecting**. Permissions apply identically across Discord slash commands, HTTP API calls, and MCP server invocations (Milestone 8).

### 3.1 Read-Only Tools (Default Permitted)

Permitted in `/ask`, `/fix` (proposal mode), `/docs` (discovery phase), and `/pr` (planning phase) once workspace/repository access is verified:

| Tool | Purpose | Input Validation & Guardrails | Resource Limits |
| --- | --- | --- | --- |
| `search_code` | Hybrid vector + BM25 search over indexed repository chunks | Mandatory `workspace_id`, `repository_id`, and `branch` filter; max `top_k` capped (default <= 20). | Timeout <= 5s; capped total returned snippet bytes. |
| `read_file` | Read bounded line range from an indexed or workspace file | Canonical path contained in repo root; blocks `.env*`/secret files and binary files; requires explicit line range or max line cap. | Timeout <= 3s; max 400 lines / 32 KB per call. |
| `list_repository` | List directory entries and tracked files in pinned revision | Canonical path contained in repo root; respects ignore rules (`.git`, `node_modules`, secrets). | Timeout <= 3s; max 500 entries per call. |
| `get_git_history` | Inspect recent commits and commit metadata on a branch | Validated branch/ref and commit range; read-only `git log` / `git show` flags only (no arbitrary git flags). | Timeout <= 5s; max 50 commits / capped diff output. |
| `search_web` | Search external technical documentation when enabled | Query length cap; domain/protocol validation (`https` only); results tagged as untrusted external data. | Timeout <= 10s; max 5–10 results; capped excerpt bytes; disabled during isolated test runs. |

All read-only tool invocations emit structured execution records (`request_id`, `tool_name`, `duration_ms`, `outcome`, truncated/redacted parameters) and return structured errors on validation failure or timeout.

### 3.2 Workspace-Scoped Inspection Tool (Milestone 6 Change Workflow)

| Tool | Action Class | Approval & Audit Rule | Isolation & Execution Guardrails |
| --- | --- | --- | --- |
| `git_diff` | Read-only workspace inspection (M06) | No mutation approval required (read-only on isolated task workspace); scoped to the active `/pr` or `/docs` task and audit-logged with execution metadata. | Runs `git diff` strictly inside the isolated task workspace root; capped output size; diff artifacts persisted to mounted volume. |

### 3.3 Mutating & Side-Effecting Tools (Explicit Approval + Audit Required)

All mutating and external side-effect tools are **disabled in `/ask` and `/fix` proposal mode**. They are available only inside an isolated per-task workspace in `/pr` and `/docs` delivery workflows (Milestone 6+), and **every tool in this table requires explicit user approval and mandatory audit logging**:

| Tool | Action Class | Approval Rule | Isolation & Execution Guardrails |
| --- | --- | --- | --- |
| `write_file` | Mutating (filesystem) | **Explicit Approval Required** (per-action or approved action bundle tied to exact target paths & content/plan). | Restricted to isolated task workspace root; blocks `.git/`, `.env*`, and symlinks escaping workspace; max file size cap. |
| `apply_patch` | Mutating (filesystem) | **Explicit Approval Required** (bound to hash of exact unified diff previewed to user). | Static diff validation before apply; target paths verified inside isolated task workspace; fails atomically if patch does not apply cleanly. |
| `run_tests` | Side-effecting (process execution) | **Explicit Approval Required** (bound to allowlisted test command and target). | Runs only allowlisted test binaries (e.g., `pytest`, `npm test`/`vitest`/`jest` without shell interpolation); isolated workspace CWD; hard timeout (e.g., <= 120s), memory/CPU caps, and restricted/no outbound network. |
| `create_branch` | Mutating (local Git ref) | **Explicit Approval Required** (part of approved `/pr` or `/docs` change bundle). | Creates only a new task branch (`difflore/<task-id>-*`) from pinned base commit; never overwrites or force-moves existing/base branches. |
| `git_commit` | Mutating (local Git history) | **Explicit Approval Required** (only after approved patch & passing/accepted test state). | Commits only staged changes inside the isolated task branch; never commits to `main`/base branch; blocks commits containing detected secrets. |
| `open_pull_request` | External side effect (GitHub API) | **Explicit Approval Required** (explicit confirmation before pushing branch and opening GitHub PR). | Pushes only the isolated task branch to origin; opens PR targeting configured `base_branch`; records PR URL, commit SHA, and rollback instructions. |

---

## 4. Approval Gate & Audit Requirements

### 4.1 Approval Contract (Fail-Closed)

1. Before any mutating tool executes, the orchestrator creates a persisted `ApprovalRequest` bound to:
   - `approval_id` (UUID)
   - `workspace_id`, `repository_id`, `base_branch`, `task_branch`, `commit_sha`
   - `conversation_id`, `requested_by_user_id`
   - `action_bundle_summary` (target files, unified diff SHA-256, allowlisted test command, PR target)
   - `expires_at` (bounded TTL)
2. Only an authorized member of the same `workspace_id` (matching policy permissions) may approve or deny via Discord button/modal or authenticated API endpoint.
3. Execution verifies `status == APPROVED`, `now < expires_at`, and exact match between the approved diff/command hash and the tool call arguments. Any mismatch fails closed and emits a `denied` audit event.

### 4.2 Mandatory Audit Log Schema

Every mutating/side-effect tool call (whether `succeeded`, `failed`, `denied`, or `timed_out`) MUST persist an immutable audit record in PostgreSQL containing:

- `event_id` (UUID) & `timestamp` (UTC)
- `request_id` (correlation ID)
- `workspace_id`, `user_id`, `repository_id`, `branch`, `commit_sha`, `conversation_id`
- `tool_name` & `action_class` (`read_only` | `mutating` | `external_side_effect`)
- `approval_id` & `approved_by_user_id` (mandatory non-null for all mutating/external side-effect tools)
- `target_summary` (sanitized file paths, branch name, or allowlisted command — **secrets redacted**)
- `outcome` (`allowed` | `denied` | `succeeded` | `failed` | `timed_out`)
- `artifact_refs` (paths on mounted artifact volume for saved diff, test output, or PR payload)
- `duration_ms`
