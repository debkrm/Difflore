# v1.2 PR 3 — Expanded Frozen Retrieval & Cross-Encoder Evaluation Report

## Overview

This report summarizes the v1.2 PR 3 retrieval and cross-encoder reranking evaluation executed against:

- **Development set:** [m11_retrieval_dev.json](../evals/datasets/m11_retrieval_dev.json) (`20` cases: `10` `exact_identifier`, `10` `natural_language_architecture`)
- **Expanded frozen test set:** [m12_retrieval_frozen.json](../evals/datasets/m12_retrieval_frozen.json) (`30` cases across `5` categories: `6` `architecture`, `6` `exact_symbol_lookup`, `6` `error_message_lookup`, `6` `cross_file_data_flow`, `6` `documentation`; strictly disjoint from `m11_retrieval_dev.json` by query, expected files, and expected symbols)
- **Backward compatibility:** [m10_frozen_benchmark.json](../evals/datasets/m10_frozen_benchmark.json) remains unchanged.

### Environment & Pinned Models

- **Indexed corpus:** `920` repository chunks (`build_repo_chunks_for_eval`)
- **Hardware:** Linux `x86_64`, Python `3.14.4`, `16` CPU cores (CPU execution)
- **Embedder:** `BAAI/bge-small-en-v1.5` (dimension `384`, cosine normalization `True`, immutable revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`)
- **Cross-Encoder Reranker:** `cross-encoder/ms-marco-MiniLM-L6-v2` (immutable revision `233902d25c440f23af6f7d6e94d2946bac0bee0a`, `max_length=512`, `max_input_chars=2000`, `truncation_policy="head_chars_with_header"`)

---

## 1. Live BGE + BM25 Hybrid Retrieval (`run_bge_retrieval_experiment.py`)

Artifact: `artifacts/evals/v12_pr3_bge_retrieval.json`

### Development Results (`20` cases, `top_k=8`, `candidate_k=16`)

| Variant / Configuration | Recall@8 | Candidate Recall@16 | MRR | Exact Symbol Hit Rate | End-to-End p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bm25_only` | 0.6417 | 0.8667 | 0.4097 | 0.6500 | 5.614 |
| `raw_query` — `vector_only` | 0.8083 | 0.8750 | 0.7225 | 0.8000 | 29.935 |
| `raw_query` — `hybrid_rrf` (**dev selected**) | **0.8917** | 0.9417 | **0.8083** | 0.9500 | 35.741 |
| `raw_query` — `hybrid_weighted` (`0.65 / 0.35`) | 0.9000 | 0.9417 | 0.7996 | **1.0000** | 40.764 |
| `raw_query` — `bm25_candidates_vector_rescore` | 0.8667 | 0.8667 | 0.7042 | 0.8000 | 43.403 |
| `bge_instructed_query` — `vector_only` | 0.8750 | 0.8917 | 0.7058 | 0.8500 | 26.577 |
| `bge_instructed_query` — `hybrid_rrf` | 0.8917 | **0.9833** | 0.8042 | 0.9500 | 35.871 |
| `bge_instructed_query` — `hybrid_weighted` (`0.50 / 0.50`) | 0.8667 | 0.9583 | 0.7896 | 0.9500 | 33.442 |
| `bge_instructed_query` — `bm25_candidates_vector_rescore` | 0.8667 | 0.8667 | 0.6958 | 0.8000 | 36.155 |

### Expanded Frozen Confirmation (`30` cases, `m12_retrieval_frozen.json`)

| Configuration | Recall@8 (95% CI) | Candidate Recall@16 (95% CI) | MRR (95% CI) | Exact Symbol Hit Rate (95% CI) | End-to-End p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bm25_only` baseline | 0.6833 (`0.5389`–`0.8111`) | 0.7833 (`0.6500`–`0.8944`) | 0.5389 (`0.3903`–`0.6875`) | 0.7667 (`0.6000`–`0.9000`) | 6.510 |
| `raw_query` `hybrid_rrf` | **0.7722** (`0.6444`–`0.8778`) | **0.8889** (`0.7833`–`0.9667`) | **0.7387** (`0.5968`–`0.8642`) | **0.8667** (`0.7333`–`0.9667`) | 41.150 |

Per-category frozen breakdown (`bm25_only` -> `hybrid_rrf`):
- `architecture`: Recall@8 `0.7500 -> 0.4722`, MRR `0.3542 -> 0.2472`, Exact Symbol `0.8333 -> 0.8333`
- `cross_file_data_flow`: Recall@8 `0.4167 -> 0.5556`, MRR `0.7500 -> 1.0000`, Exact Symbol `0.8333 -> 1.0000`
- `documentation`: Recall@8 `0.4167 -> 1.0000`, MRR `0.2292 -> 0.7238`, Exact Symbol `0.5000 -> 0.6667`
- `error_message_lookup`: Recall@8 `0.8333 -> 0.8333`, MRR `0.6111 -> 0.7222`, Exact Symbol `0.6667 -> 0.8333`
- `exact_symbol_lookup`: Recall@8 `1.0000 -> 1.0000`, MRR `0.7500 -> 1.0000`, Exact Symbol `1.0000 -> 1.0000`

**Finding:** Expanding the frozen benchmark resolves the PR 2 adoption deadlock. `BAAI/bge-small-en-v1.5` + BM25 `hybrid_rrf` improves `dev` over `bm25_only`, remains well within the `250.0 ms` p95 latency budget (`35.741 ms` dev, `41.150 ms` frozen), improves overall frozen Recall@8 (`+0.0889`) and MRR (`+0.1998`), and does not degrade exact symbol lookup (`1.0000` Recall@8 and `1.0000` MRR).

---

## 2. Live Cross-Encoder Reranking (`run_cross_encoder_rerank_experiment.py`)

Artifact: `artifacts/evals/v12_pr3_cross_encoder_rerank.json` (`BGE_QUERY_INSTRUCTION` enabled on dense query embeddings; `latency_budget_ms=250.0`)

### Development Results (`20` cases, `top_k=8`)

| Configuration | Recall@8 | Candidate Recall@K | MRR | Exact Symbol | Retrieval p95 (ms) | Rerank p95 (ms) | End-to-End p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25_only` (baseline) | 0.6417 | — | 0.4097 | 0.6500 | — | — | 5.515 |
| `hybrid_rrf` (best dev baseline) | 0.8917 | — | 0.8042 | 0.9500 | — | — | 34.496 |
| `bm25_only_top_16` | 0.8667 | 0.8667 | 0.7917 | 0.8000 | 7.207 | 1148.545 | 1155.686 |
| `bm25_only_top_32` | 0.9667 | 0.9833 | 0.9083 | 1.0000 | 6.601 | 2494.507 | 2498.189 |
| `bm25_only_top_50` | 0.9667 | 0.9833 | 0.9083 | 1.0000 | 8.193 | 3681.200 | 3686.958 |
| `hybrid_rrf_top_16` (**dev selected**) | **0.9667** | 0.9833 | **0.9417** | **1.0000** | 39.023 | 1207.633 | **1242.274** |
| `hybrid_rrf_top_32` | 0.9667 | 0.9833 | 0.9000 | 1.0000 | 37.856 | 2477.401 | 2513.761 |
| `hybrid_rrf_top_50` | 0.9417 | 0.9833 | 0.9000 | 1.0000 | 43.654 | 4272.259 | 4310.899 |

### Expanded Frozen Confirmation (`30` cases, `hybrid_rrf` vs `hybrid_rrf_top_16`)

| Metric | `hybrid_rrf` (no cross-encoder) | `hybrid_rrf_top_16` (`CrossEncoderReranker`) |
| --- | ---: | ---: |
| Overall Recall@8 (95% CI) | 0.7556 (`0.6167`–`0.8667`) | **0.8722** (`0.7667`–`0.9556`) |
| Overall Candidate Recall@K | 0.7556 | **0.9056** |
| Overall MRR (95% CI) | 0.7206 (`0.5628`–`0.8500`) | **0.8750** (`0.7667`–`0.9500`) |
| Overall Exact Symbol Hit Rate | 0.8333 | **0.9000** |
| End-to-End Mean / p50 / p95 (ms) | 37.159 / 37.733 / **45.403** | 1234.612 / 1217.396 / **1364.137** |
| `architecture` Recall@8 / MRR / Sym | 0.3056 / 0.1861 / 0.6667 | **0.7778 / 0.6250 / 1.0000** |
| `cross_file_data_flow` Recall@8 / MRR / Sym | 0.6389 / 0.9167 / 1.0000 | **0.7500** / 0.9167 / 1.0000 |
| `documentation` Recall@8 / MRR / Sym | 1.0000 / 0.7778 / 0.6667 | 1.0000 / **1.0000** / 0.6667 |
| `error_message_lookup` Recall@8 / MRR / Sym | 0.8333 / 0.7222 / 0.8333 | 0.8333 / **0.8333** / 0.8333 |
| `exact_symbol_lookup` Recall@8 / MRR / Sym | 1.0000 / 1.0000 / 1.0000 | 1.0000 / 1.0000 / 1.0000 |

### PR 3 Acceptance Gate Verdict

- `improves_dev_quality`: `True` (`Recall@8` `0.8917 -> 0.9667`, `MRR` `0.8042 -> 0.9417`)
- `frozen_confirmed`: `True` (`Recall@8` `0.7556 -> 0.8722`, `MRR` `0.7206 -> 0.8750`)
- `within_latency_budget`: `False` (`dev_e2e_p95_ms = 1242.274 > 250.0`)
- `dev_gate_passed`: `False`
- `adopted`: **`False`**

---

## 3. Adoption Decision & Hosted LLM Note

1. **Keep `hybrid` (`RetrievalService.search(..., mode="hybrid")`) and `BAAI/bge-small-en-v1.5` (`EMBEDDING_MODEL`) as the validated hybrid retrieval target**, while preserving `EMBEDDING_PROVIDER=hash` as the zero-dependency CI/offline default in [config.py](../src/difflore/core/config.py).
2. **Do not adopt `CrossEncoderReranker` as the production default (`adopted=False`):** Although `cross-encoder/ms-marco-MiniLM-L6-v2` delivers strong ranking gains on both `dev` and `frozen_test` (especially `architecture` frozen `Recall@8` `0.3056 -> 0.7778`), CPU reranking at `top_16` adds `1207.6 ms` p95 latency and violates the `250.0 ms` latency budget. Keep `SimpleLexicalReranker` as default and retain `CrossEncoderReranker` as an opt-in/experimental reranker (e.g., for GPU deployments or latency-tolerant workflows).
3. **LLM baselines:** Because default retrieval and reranker production settings remain unchanged (`hybrid` + `SimpleLexicalReranker`), PR 1's measured hosted LLM baselines (`gemini-3.5-flash-lite`, `qwen/qwen4-35b-a3b`) remain applicable without re-running; live local Ollama full-benchmark runs remain excluded due to local hardware constraints.
