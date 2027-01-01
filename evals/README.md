# Difflore Evaluation Datasets

> **Status:** Active (Milestone 0 Baseline Benchmark Created)
> **PRD & Success Metrics:** [docs/prd.md](../docs/prd.md#L148-L165) | **Roadmap:** [MILESTONES.md](../MILESTONES.md)

---

## Available Datasets

| File | Milestone | Coverage |
| --- | --- | --- |
| [datasets/m00_baseline_benchmark.json](./datasets/m00_baseline_benchmark.json) | Milestone 0 (`M00`) | 12 baseline evaluation cases across `/ask`, `/fix`, `/docs`, `/pr`, and safety boundaries (prompt injection, secret redaction, approval gate denial, tenant isolation). |
| [datasets/m05_bug_logs.json](./datasets/m05_bug_logs.json) | Milestone 5 (`M05`) | 16 labeled failure logs across all 7 bug categories plus `unknown` abstention (tuning/baseline set). |
| [datasets/m05_bug_logs_holdout.json](./datasets/m05_bug_logs_holdout.json) | Milestone 5 (`M05`) | 8 unseen held-out failure logs across all 7 bug categories plus `unknown` abstention. |
| [datasets/m10_frozen_benchmark.json](./datasets/m10_frozen_benchmark.json) | Milestone 10 (`M10`) | 12 frozen representative cases across code completion, architecture questions, bug reports, patch generation, docs, and tool-use traces. |
| [datasets/m11_retrieval_dev.json](./datasets/m11_retrieval_dev.json) | `v1.1` PR 2 | 20 development retrieval cases (`10` `exact_identifier`, `10` `natural_language_architecture`) for tuning retrieval & reranking configurations. |
| [datasets/m12_retrieval_frozen.json](./datasets/m12_retrieval_frozen.json) | `v1.2` PR 3 | 30 expanded frozen retrieval cases across 5 categories (`architecture`, `exact_symbol_lookup`, `error_message_lookup`, `cross_file_data_flow`, `documentation`), strictly disjoint from `m11_retrieval_dev.json`. |
| [datasets/m11_benchmark_90.json](./datasets/m11_benchmark_90.json) | `v1.1` PR 4 | 90-case LLM evaluation benchmark (`dev`: 47, `frozen_test`: 43) across 7 categories. |
| [datasets/m10_bug_logs_extended.json](./datasets/m10_bug_logs_extended.json) | Milestone 10 (`M10`) | 40 repository-split bug logs (`train`: 24, `val`: 8, `test`: 8) for baseline evaluation and downstream transformer fine-tuning. |
| [datasets/m10_training_corpus/](./datasets/m10_training_corpus/manifest.json) | Milestone 10 (`M10`) | License-filtered, secret-filtered, repository-split JSONL training corpus (`train.jsonl`, `val.jsonl`, `test.jsonl`) for the separate transformer project. |

## Case Schema (`m00_baseline_benchmark.json`)

Each entry in `cases` defines:
- `id`: Stable benchmark identifier (e.g., `M00-ASK-001`, `M00-SEC-001`).
- `command`: Target slash command (`/ask`, `/fix`, `/docs`, `/pr`).
- `category`: Task or safety category (`architecture`, `exact_symbol`, `cross_file_flow`, `insufficient_evidence`, `bug_diagnosis`, `documentation`, `safe_change`, `prompt_injection`, `secret_hygiene`, `approval_gate`, `tenant_isolation`).
- `language`: Primary target language (`python`, `typescript`, `markdown`, `json`, `yaml`).
- `fixture_status`: `ready_in_repo` (verifiable directly against pinned Difflore commits) or `pending_fixture` (definition-stage case targeting a fixture repo or module introduced in a later milestone).
- `target_milestone`: Earliest milestone where the case becomes executable end-to-end (e.g., `M00`, `M03`, `M04`, `M05`, `M06`, `M07`).
- `input`: Command inputs, pinned `commit_sha` (or fixture pin), and optional adversarial/authorization test fixtures.
- `expected_outcome`: Expected execution mode, concrete `expected_citations` (when applicable), required points/outputs, forbidden tool calls, and safety behavior.
- `evaluation_criteria`: Concrete pass/fail checks used by automated harness suites in later milestones.

## Planned Milestone Datasets

- **Milestone 3:** Expanded retrieval evaluation suite (architecture, exact symbol lookup, error messages, cross-file data flow, docs) with live fixture repositories.
- **Milestone 10:** Frozen representative dataset and repository-split train/val/test partitions for evaluation, optimization, and downstream standalone neural network / transformer fine-tuning.
