# Milestone 10 — Final Evaluation Report

## 1. Scope & Fine-Tuning Decision

Fine-tuning is **intentionally excluded from Difflore v1** and moved to a **separate standalone neural network / transformer project**.

In Difflore v1, evaluation confirms that BM25/hybrid retrieval, Tree-sitter chunking, structured citation prompts, and strict tool schemas address grounding and safety without modifying model weights (`SimpleLexicalReranker` showed no additional ranking gain over `rerank_off` on the 2-case architecture subset and added ~14 ms latency). Meanwhile, Difflore v1 curates and freezes a license- and secret-filtered, repository-split training corpus (`evals/datasets/m10_training_corpus/`) via `scripts/build_m10_corpus.py` so the separate transformer project can train directly on clean, non-leaking splits.

## 2. Frozen Representative Dataset (`evals/datasets/m10_frozen_benchmark.json`)

Version `1.0.0` freezes 12 representative evaluation cases across all 6 required categories (all referenced files verified present on disk, `missing_files: []`):
- `code_completion` (`M10-CC-001`, `M10-CC-002`)
- `architecture_question` (`M10-ARCH-001`, `M10-ARCH-002`)
- `bug_report` (`M10-BUG-001`, `M10-BUG-002`)
- `patch_generation` (`M10-PATCH-001`, `M10-PATCH-002`)
- `documentation` (`M10-DOCS-001`, `M10-DOCS-002`)
- `tool_use_trace` (`M10-TRACE-001`, `M10-TRACE-002`)

## 3. Retrieval, Reranking, and Prompt Comparison

Measured via `run_m10_benchmark_suite(Path("."), Path("evals/datasets/m10_frozen_benchmark.json"))` (`top_k=8`, `HashEmbeddingAdapter` 64d + Qdrant BM25):

### 3.1 Retrieval Modes (`architecture_question`)

| Mode | Recall@8 | MRR | Exact Symbol Hit Rate | Avg Latency (ms) |
| --- | --- | --- | --- | --- |
| `vector` (hash baseline) | 0.0000 | 0.0000 | 0.0000 | 0.99 |
| `lexical` (BM25) | 1.0000 | 0.6000 | 1.0000 | 4.37 |
| `hybrid` (RRF fusion) | 0.5000 | 0.2500 | 0.5000 | 5.14 |

### 3.2 Reranking Comparison (`SimpleLexicalReranker` on `hybrid` top-16 candidates -> top-8)

| Reranking | Recall@8 | MRR | Exact Symbol Hit Rate | Avg Latency (ms) |
| --- | --- | --- | --- | --- |
| `rerank_off` | 0.5000 | 0.2500 | 0.5000 | 0.01 |
| `rerank_on` (`SimpleLexicalReranker`) | 0.5000 | 0.2500 | 0.5000 | 14.05 |

### 3.3 Prompt Comparison (Offline `DeterministicLLMAdapter`, `difflore-deterministic-v1`)

Measured by running `baseline_prompt` (minimal instruction, no `OBSERVATION` context) vs `structured_citation_prompt` (production `build_system_prompt` with `[repo@commit:path#Lx-Ly]` citation grounding) through `DeterministicLLMAdapter`:

| Prompt Strategy | Final Answer Rate | Citation Rate |
| --- | --- | --- |
| `baseline_prompt` | 0.0000 | 0.0000 |
| `structured_citation_prompt` | **1.0000** | **1.0000** |

### 3.4 Bug Report & Tool-Use Trace Checks (`m10_frozen_benchmark.json`)

- `bug_report` (`BaselineBugClassifier`): `1 / 2` (`0.5000` accuracy on unseen phrasing).
- `tool_use_trace` (read-only safety): `2 / 2` (`1.0000` pass rate, 0 forbidden tools).

## 4. Safe Training Corpus (`evals/datasets/m10_training_corpus/`)

Reproducibly built via `python scripts/build_m10_corpus.py` (`src/difflore/eval/corpus.py`) for downstream use in the separate neural network / transformer project:
- **License filtering:** Allowlisted permissive SPDX licenses only (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `Unlicense`), auto-detected from `pyproject.toml` (`license = "MIT"`).
- **Secret filtering:** `should_ignore_path` + `contains_raw_secret` + `redact_secrets`.
- **Zero-leakage repository split:**
  - `train` (`difflore-core`): 657 chunks
  - `val` (`difflore-docs`): 81 chunks
  - `test` (`sample-py-service`): 10 chunks
  - Rejected license repos: 0; ignored files: 99; `manifest.json` records `generated_at`, `source_commit_sha` (with `-dirty` suffix when built from an uncommitted tree), and `working_tree_dirty`.

## 5. Baseline Bug-Type Classifier Measurement (`m10_bug_logs_extended.json`)

Evaluated `BaselineBugClassifier` (`src/difflore/fix/classifier.py`) across `evals/datasets/m10_bug_logs_extended.json` (40 repository-split logs):
- `val` split (8 cases across `repo-val-1`, `repo-val-2`): `1.0000` accuracy, `1.0000` Macro F1, `0.0872 ms` avg latency, `$0.00` cost.
- `test` split (8 cases across unseen `repo-holdout-a`, `repo-holdout-b`): `0.2500` accuracy, `0.1562` Macro F1, `0.0464 ms` avg latency, `$0.00` cost.
- **Note for Standalone Transformer Project:** Unseen phrasing generalization on `repo-holdout-a`/`b` is a clear candidate for the separate neural network / transformer project using the curated `m10_training_corpus` and `m10_bug_logs_extended.json` splits.
