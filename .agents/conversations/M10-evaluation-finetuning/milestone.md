# Milestone 10 — Evaluation, optimization, and corpus curation

**Goal:** Measure and optimize retrieval and baseline model behavior, and curate a safe dataset for a separate neural network / transformer fine-tuning project.

Fine-tuning is intentionally excluded from Difflore v1 and moved to a separate standalone neural network / transformer project.

## Work Items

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

## Deliverables

- Final evaluation report (including rationale for separating neural network / transformer fine-tuning into a standalone project).
- Curated and filtered training dataset (repository-split `train`/`val`/`test`).
- Model registry/versioning notes.
- Deployment recommendation: baseline model + hybrid retrieval.

## Exit Criteria

- Representative benchmark and safe, repository-split training corpus are frozen and verified.
- Retrieval and baseline model behavior are measured without introducing security, licensing, latency, or cost regressions.
- Model versioning and rollback to the baseline configuration work without data migration.
