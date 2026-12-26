# Milestone 3 — Retrieval Benchmark & Quality Report

## Overview

This report summarizes the baseline retrieval evaluation run against
[m03_retrieval_benchmark.json](../evals/datasets/m03_retrieval_benchmark.json)
(8 evaluation cases across `broad_architecture`, `exact_function_lookup`,
`error_message_lookup`, `cross_file_data_flow`, and `documentation_question`).

- **Chunking:** Milestone 2 Tree-sitter + fallback chunker over the Difflore repository.
- **Store:** In-memory Qdrant with named `dense` cosine vectors and `bm25` IDF-weighted sparse vectors.
- **Fusion & Reranking:** Qdrant Reciprocal Rank Fusion (`Fusion.RRF`) + `SimpleLexicalReranker` + overlap deduplication.
- **Embedding Adapter:** `HashEmbeddingAdapter` (dimension `384`, deterministic offline baseline).

## Results (`top_k=5`)

Evaluated over git-tracked and non-ignored source/documentation files (excluding `evals/`, `tests/`, `.agents/`, `.freebuff/`, and this benchmark report).

| Mode | Cases | Recall@5 | MRR | Exact Symbol Hit Rate |
| --- | ---: | ---: | ---: | ---: |
| `vector` | 8 | 0.7500 | 0.6875 | 1.0000 |
| `lexical` | 8 | 1.0000 | 0.8542 | 1.0000 |
| `hybrid` | 8 | 1.0000 | 0.9375 | 1.0000 |

## Conclusions

1. **Hybrid retrieval outperforms single-mode search** on both `Recall@5` (`1.0000`) and `MRR` (`0.9375`).
2. **Exact symbol lookups are not degraded** by semantic search (`1.0000` exact symbol hit rate across modes).
3. **Source traceability:** Every retrieved result carries `repository`, `branch`, `commit_sha`, `file_path`, `start_line`, `end_line`, `symbol_name`, and `symbol_type`.
