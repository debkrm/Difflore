# Milestone 3 — Embeddings, vector search, and hybrid retrieval

## Goal

Implement a high-recall, source-citing RAG layer.

## Work items

- Generate embeddings for code and documentation chunks.
- Store vectors and metadata in Qdrant.
- Add Qdrant BM25 text search over stored chunk payloads for exact identifiers, filenames, error messages, and API names.
- Combine dense vector and BM25 results using Qdrant's hybrid query support or reciprocal rank fusion.
- Add optional reranking for the top candidate set.
- Deduplicate overlapping chunks and enforce context budgets.
- Build a context assembler that includes file paths, line numbers, symbol names, and commit information.
- Add repository, branch, language, path, and symbol filters.
- Cache embedding requests and retrieval results in Redis where safe.
- Create retrieval evaluation cases for:
  - broad architecture questions
  - exact function lookup
  - error-message lookup
  - cross-file data flow
  - documentation questions

## Deliverables

- Retrieval service with vector, lexical, and hybrid modes.
- RAG context builder with citations.
- Retrieval benchmark and quality report.

## Exit criteria

- `/ask` can retrieve relevant source material for the benchmark questions.
- Answers cite repository, file path, and line range.
- Exact symbol searches are not degraded by semantic search.
