# Difflore — Threat Model and Tool Permission Policy

> **Status:** Stub (To be completed in Milestone 0 — Product definition and safety boundaries).
> See [MILESTONES.md](../MILESTONES.md) Milestone 0 & Section 6 (Scope guardrails).

## 1. Trust Boundaries

- **Trusted:** System instructions, verified policy rules, authenticated workspace/user metadata.
- **Untrusted:** Indexed repository contents, user-supplied error logs, retrieved web pages, third-party metadata.

## 2. Threat Scenarios & Mitigations

- **Prompt Injection in Source Files / Web Results:** TODO
- **Secret Leakage (tokens, `.env`, repository secrets):** TODO
- **Unsafe Tool Calls / Command Injection / Path Traversal:** TODO
- **Cross-Tenant Data Access (`user`, `workspace`, `repository`, `branch`, `conversation`):** TODO

## 3. Tool Permission Policy

### Read-Only Tools (Default Permitted)

- TODO: `search_code`, `read_file`, `list_repository`, `get_git_history`, `search_web` — input validation, size limits, timeouts.

### Mutating & External Side-Effect Tools (Explicit Approval + Audit Required)

- TODO: `write_file`, `apply_patch`, `run_tests`, `git_diff`, `create_branch`, `git_commit`, `open_pull_request` — approval rule, branch/workspace isolation, allowlists, audit log fields.
