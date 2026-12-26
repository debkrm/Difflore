# Milestone 5 — Bug diagnosis and `/fix` proposal mode

**Goal:** Diagnose failures and produce a reviewable patch without applying it automatically.

## Work Items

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

## Deliverables

- Bug-log dataset and classifier evaluation.
- `/fix` diagnosis flow.
- Reviewable patch output with file and line references.
- Test-selection and test-plan generation.

## Exit Criteria

- Difflore can diagnose a curated set of failures and explain its evidence.
- Generated patches are never applied without explicit approval.
- The system reports when evidence is insufficient instead of inventing a fix.
