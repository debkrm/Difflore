# Milestone 6 — Safe code changes, tests, branches, and `/pr`

**Goal:** Let the agent make controlled changes and create pull requests.

## Work items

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

## Deliverables

- End-to-end approved change workflow.
- Pull request creation through GitHub API.
- Audit trail for every file write, command, commit, and external API call.
- Stored artifacts for diffs and test reports.

## Exit criteria

- A user can approve a change, watch tests run, and receive a PR link.
- Unapproved write, commit, or PR actions are rejected.
- A failed agent run cannot corrupt the user's primary branch.
