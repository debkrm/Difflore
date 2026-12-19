# Milestone 0 Review Log

Status: PENDING IMPLEMENTATION

> Reviewer-only file. Append `## Review Round 1` below after independently verifying `implementation.md` and Milestone 0 deliverables.

## Review Round 1

Status: APPROVED

- **Date:** 2026-12-19
- **Reviewed Implementation Round:** Round 1
- **Reviewer:** Buffy

### Milestone Gate Check
- Work item — Lock Discord Gateway bot with slash commands: PASS — `docs/prd.md` §1.1, §2 and `docs/adr/0001-locked-v1-architecture.md` §2.
- Work item — Lock GitHub as first repository provider: PASS — `docs/prd.md` §1.1–1.2, ADR §2; GitLab/Bitbucket/Azure/Gitea explicitly deferred.
- Work item — Lock language set (Python, JavaScript/TypeScript, Markdown, JSON, YAML): PASS — PRD §1.1/§2, ADR §2, with Tree-sitter + text fallback.
- Work item — Lock Docker Compose, local model/embedding adapters, Qdrant, PostgreSQL, Redis, RQ, mounted artifact volume: PASS — PRD §1.1, ADR §2 and §3 topology.
- Work item — Command contracts for `/ask`, `/fix`, `/docs`, `/pr`: PASS — PRD §3.1–3.4 includes inputs, mode, tools, output, error/fallback contracts and canonical citation format.
- Work item — Read-only vs approval-required actions: PASS — `docs/threat-model.md` §3.1 (5 read-only tools) and §3.2 (approval-gated mutating/side-effect tools).
- Work item — Tenant boundaries (user, workspace, repository, branch, conversation): PASS — PRD §4 table covers all five levels with isolation rules.
- Work item — Success metrics and benchmark set: PASS — PRD §5 quantitative thresholds; `evals/datasets/m00_baseline_benchmark.json` has 12 cases across `/ask`, `/fix`, `/docs`, `/pr` and safety cases.
- Work item — Threat model (prompt injection, secrets, unsafe tool calls): PASS — `docs/threat-model.md` TM-01 through TM-06 with mitigations, plus §4 approval contract and audit schema.
- Deliverable — PRD (`docs/prd.md`): PASS — substantive specification, no stubs.
- Deliverable — ADR (`docs/adr/0001-locked-v1-architecture.md`): PASS — substantive decisions, topology, tradeoffs, upgrade paths.
- Deliverable — Threat model and tool permission policy (`docs/threat-model.md`): PASS — trust boundaries, threats, per-tool rules, approval and audit requirements.
- Deliverable — Initial evaluation dataset (`evals/datasets/m00_baseline_benchmark.json`): PASS — 12 valid cases with expected outcomes and evaluation criteria; minor fixture gaps noted in Finding 2.
- Exit criterion — Team can explain v1 supported vs. explicitly not supported: PASS — PRD §1.1 vs §1.2.
- Exit criterion — Every mutating tool has an approval rule and audit requirement: PASS — threat-model §3.2 and §4.2 cover `write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request` (matching AGENTS.md §6), with `approval_id` required and audit schema defined.
- Scope / free-build guardrails: PASS — no Milestone 1+ application code, no deferred surfaces introduced, no paid SaaS dependency required; only M0 docs and dataset changed.

### Independent Verification Runs
- `python -c "..."` (deliverable existence, TODO scan, JSON parse, unique IDs, command and language coverage) -> `OK: 5 deliverables verified, 12 eval cases valid, 0 TODOs` (exit 0)
- `python -m json.tool evals/datasets/m00_baseline_benchmark.json > /dev/null` -> valid JSON, no output (exit 0)
- `grep -rniE '\b(TODO|TBD|FIXME|XXX|PLACEHOLDER)\b' docs evals .agents/conversations/M00-product-definition/implementation.md` -> only match is the phrase "placeholder-only" in `docs/threat-model.md:30`; no unresolved stubs (exit 0)
- Relative link existence scan over `docs/prd.md`, `docs/adr/0001-locked-v1-architecture.md`, `docs/threat-model.md`, `evals/README.md` -> all relative file targets exist (exit 0)
- `git status --short` -> only `docs/prd.md`, `docs/adr/0001-locked-v1-architecture.md`, `docs/threat-model.md`, `evals/README.md`, `.agents/conversations/M00-product-definition/implementation.md` modified and `evals/datasets/m00_baseline_benchmark.json` added (exit 0)
- `git diff --stat` -> 5 files changed, 365 insertions(+), 45 deletions(-); no source, test, or config files touched (exit 0)

### Prior Findings Status
- None — initial review round.

### Findings

## Finding 1

Severity: Minor
Status: Open
Location: evals/README.md:4

The line anchor `../docs/prd.md#L146-L165` points to PRD §5 "Success Metrics and v1 Exit Criteria", but §5 starts at line 148, not 146.

Expected:
- Line anchor matches the start of the referenced section (`#L148-L165`), or the anchor is omitted.

Evidence:
- `grep -n '^## 5\.' docs/prd.md` -> `148:## 5. Success Metrics and v1 Exit Criteria`
- `wc -l docs/prd.md` -> `165 docs/prd.md`

## Finding 2

Severity: Minor
Status: Open
Location: evals/datasets/m00_baseline_benchmark.json:1-274

Several benchmark cases reference repositories that do not exist in the workspace or are not pinned to a commit: `sample-org/sample-py-service`, `sample-org/sample-ts-api`, `sample-org/adversarial-repo`, and `difflore/difflore`. Case `M00-PR-001` targets `src/difflore/integrations/github.py` (class `GitHubClient.get_repository`), which does not exist in this repository yet. Cases `M00-ASK-002` and `M00-ASK-003` describe required points but do not name concrete expected symbols, file paths, or line ranges. The dataset is valid as a definition-stage benchmark, but cannot be executed or auto-graded against a concrete revision without fixture repositories and commit pins.

Expected:
- Per the M0 deliverable "Initial evaluation dataset with expected answers or outcomes", each case is either pinned to a concrete repository and commit SHA or explicitly marked as a fixture to be created, with concrete expected citations where the case requires them.

Evidence:
- `git status --short` shows no fixture repositories or source module `src/difflore/integrations/github.py` in the tree.
- `evals/datasets/m00_baseline_benchmark.json` cases `M00-ASK-002`, `M00-ASK-003`, `M00-FIX-001`, `M00-DOCS-001`, `M00-PR-001` use `repository` values without a `commit_sha` field.

## Finding 3

Severity: Nit
Status: Open
Location: docs/threat-model.md:59-66

`git_diff` appears in the §3.2 table titled "Mutating & Side-Effecting Tools" but its Approval Rule cell does not say "Explicit Approval Required" (it is labeled workspace inspection and logged). This matches the AGENTS.md §6 list of mutating/side-effect tools and the implementor's stated assumption, but MILESTONES.md M6 lists `git_diff` under "Implement mutating tools". The wording can be read as a missing approval rule.

Expected:
- Classify `git_diff` explicitly as read-only workspace inspection (with audit logging) or give it an explicit approval rule.

Evidence:
- `docs/threat-model.md` §3.2 row `git_diff`: `Workspace inspection (M06 change workflow)` / `Scoped to isolated task workspace (no external side effect; logged alongside change workflow)`.

## Finding 4

Severity: Nit
Status: Open
Location: README.md:6-8

README still shows `Current Phase: Pre-Milestone 0 (Rough Project Structure)` while the M0 deliverables are complete and ready for approval.

Expected:
- Project status text matches the current milestone state.

Evidence:
- `README.md` line 6: `> **Current Phase:** Pre-Milestone 0 (Rough Project Structure) — see`.

No Critical or Major findings. All deliverables and exit criteria pass.

## Review Round 2

Status: APPROVED

- **Date:** 2026-12-19
- **Reviewed Implementation Round:** Round 2
- **Reviewer:** Buffy

### Milestone Gate Check
- Deliverables exist and are substantive (`README.md`, `docs/prd.md`, `docs/adr/0001-locked-v1-architecture.md`, `docs/threat-model.md`, `evals/README.md`, `evals/datasets/m00_baseline_benchmark.json`): PASS — all files present; placeholder scan returned no matches.
- Round 1 findings addressed: PASS — Findings 1–4 resolved (see Prior Findings Status).
- Mutating tools approval/audit rule: PASS — `docs/threat-model.md` §3.3 lists exactly the 6 explicit-approval tools (`write_file`, `apply_patch`, `run_tests`, `create_branch`, `git_commit`, `open_pull_request`), matching `AGENTS.md` §6; `git_diff` is separated into §3.2 as read-only workspace inspection with audit logging.
- Scope / free-build guardrails: PASS — Round 2 changes touch only `README.md`, `docs/threat-model.md`, `evals/README.md`, `evals/datasets/m00_baseline_benchmark.json`, and `implementation.md`; no Milestone 1+ application code or deferred surfaces added.
- Exit criteria remain met: PASS — PRD §1.1/§1.2 scope, §5 metrics, threat-model approval/audit rules, and existing `Status: APPROVED` in Review Round 1.

### Independent Verification Runs
- `python - <<'EOF' ... EOF` (deliverable existence, TODO/placeholder scan, PRD anchor and line check, dataset schema, threat-model headings/tool table, README phase) -> `TODO hits: []`; `prd total lines: 165`; line 148 `## 5. Success Metrics and v1 Exit Criteria`; `README anchor present: True`; `dataset_id: difflore-m00-baseline-v1 version: 1.1.0 cases: 12`; `all fixture_status: True`; `all target_milestone: True`; `cases missing commit_sha: []`; `ready_in_repo: ['M00-ASK-001', 'M00-ASK-004']`; `pending_fixture w/o fixture_spec: []`; `duplicate ids: False`; `has 3.2 heading: True`; `has 3.3 heading: True`; `git_diff in 3.2: True`; `mutating rows: [('write_file', '', ''), ('apply_patch', '', ''), ('', 'run_tests', ''), ('create_branch', '', ''), ('git_commit', '', ''), ('', '', 'open_pull_request')]`; `README phase stale: False` (exit 0)
- `grep -nE "TODO|TBD|FIXME|XXX|PLACEHOLDER" README.md docs/prd.md docs/adr/0001-locked-v1-architecture.md docs/threat-model.md evals/README.md evals/datasets/m00_baseline_benchmark.json` -> no output (exit 1)
- `git show b0ab702:MILESTONES.md` line checks -> line 15 `### Locked decisions for the first production milestone`; line 35 Deployment row; line 39 `### Free-build rule`; line 86 `Docker Compose`; line 93 closing code fence (exit 0)
- `git diff b0ab702 83c3b35 -- MILESTONES.md | wc -l` -> `0` (exit 0)
- `git branch --show-current` -> `milestone/m00-product-definition`; `git log --oneline -3` -> `83c3b35 docs(m00): complete Milestone 0 product definition and safety boundaries`, `b0ab702 chore: initialize Difflore structure, skills, rulebook, and M1 CI plan` (exit 0)
- `git status --short` -> only `implementation.md`, `README.md`, `docs/threat-model.md`, `evals/README.md`, `evals/datasets/m00_baseline_benchmark.json` modified before this review append (exit 0)
- `git diff -- README.md evals/README.md docs/threat-model.md` -> inspected; changes match the Round 2 fixes only (exit 0)

### Prior Findings Status
- Finding 1 (from Round 1): Resolved — `evals/README.md:4` now links `../docs/prd.md#L148-L165`; verified `docs/prd.md` line 148 is `## 5. Success Metrics and v1 Exit Criteria` and the file has 165 lines.
- Finding 2 (from Round 1): Resolved — `evals/datasets/m00_baseline_benchmark.json` version `1.1.0` adds `fixture_status`, `target_milestone`, `commit_sha`, `fixture_spec` for all pending cases, and concrete `expected_citations` for `M00-ASK-001`, `M00-ASK-002`, `M00-ASK-003`, `M00-ASK-004`, `M00-FIX-001`, and `M00-DOCS-001`; `M00-ASK-001` and `M00-ASK-004` are marked `ready_in_repo` and pinned to `debkrm/Difflore@b0ab702`. Remaining citation boundary nit noted as new Finding 5.
- Finding 3 (from Round 1): Resolved — `git_diff` moved to `docs/threat-model.md` §3.2 `Workspace-Scoped Inspection Tool (Milestone 6 Change Workflow)` classified as read-only workspace inspection with scoping and audit logging; §3.3 `Mutating & Side-Effecting Tools` contains the 6 explicit-approval tools.
- Finding 4 (from Round 1): Resolved — `README.md:6` now reads `Milestone 0 Complete (Product Definition & Safety Boundaries)`; string `Pre-Milestone 0` is absent.

### Findings

## Finding 5

Severity: Nit
Status: Open
Location: evals/datasets/m00_baseline_benchmark.json:26-27

`M00-ASK-001` expected citation pins `MILESTONES.md` lines `15-34`, but the locked-decisions table continues to line 35 (`| Deployment | **Docker Compose** | ...`). The range ends one line before the last locked-decision row.

Expected:
- Citation range covers the full locked-decisions table (`15-35`), or omits the table header intentionally.

Evidence:
- `evals/datasets/m00_baseline_benchmark.json` lines 26-27: `"start_line": 15`, `"end_line": 34`.
- `git show b0ab702:MILESTONES.md` line 35: `| Deployment | **Docker Compose** | One-command local and single-host deployment with no orchestration platform required for this phase. |`.

No Critical or Major findings. All Round 1 findings are resolved and the milestone remains approved.
