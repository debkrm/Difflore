# Difflore Evaluation Datasets

> **Status:** Active (Milestone 0 Baseline Benchmark Created)
> **PRD & Success Metrics:** [docs/prd.md](../docs/prd.md#L146-L165) | **Roadmap:** [MILESTONES.md](../MILESTONES.md)

---

## Available Datasets

| File | Milestone | Coverage |
| --- | --- | --- |
| [datasets/m00_baseline_benchmark.json](./datasets/m00_baseline_benchmark.json) | Milestone 0 (`M00`) | 12 baseline evaluation cases across `/ask`, `/fix`, `/docs`, `/pr`, and safety boundaries (prompt injection, secret redaction, approval gate denial, tenant isolation). |

## Case Schema (`m00_baseline_benchmark.json`)

Each entry in `cases` defines:
- `id`: Stable benchmark identifier (e.g., `M00-ASK-001`, `M00-SEC-001`).
- `command`: Target slash command (`/ask`, `/fix`, `/docs`, `/pr`).
- `category`: Task or safety category (`architecture`, `exact_symbol`, `cross_file_flow`, `insufficient_evidence`, `bug_diagnosis`, `documentation`, `safe_change`, `prompt_injection`, `secret_hygiene`, `approval_gate`, `tenant_isolation`).
- `language`: Primary target language (`python`, `typescript`, `markdown`, `json`, `yaml`).
- `input`: Command inputs and optional adversarial/authorization test fixtures.
- `expected_outcome`: Expected execution mode, required citations/outputs, forbidden tool calls, and safety behavior.
- `evaluation_criteria`: Concrete pass/fail checks used by automated harness suites in later milestones.

## Planned Milestone Datasets

- **Milestone 3:** Expanded retrieval evaluation suite (architecture, exact symbol lookup, error messages, cross-file data flow, docs).
- **Milestone 5:** Curated bug-log dataset and classifier evaluation.
- **Milestone 10:** Frozen representative dataset and repository-split train/val/test partitions for optimization and fine-tuning decisions.
