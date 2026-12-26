# Milestone 2 — Repository ingestion and intelligent code chunking

## Goal

Reliably turn a repository into searchable, versioned knowledge.

## Work items

- Clone repositories into isolated temporary workspaces.
- Support branch and commit pinning so answers can identify the source revision.
- Ignore generated files, binaries, vendored dependencies, secrets, and oversized files.
- Parse Python, JavaScript/TypeScript, Markdown, JSON, and YAML with Tree-sitter where available, with a safe text fallback.
- Chunk code by function, class, method, module, and meaningful documentation section.
- Preserve metadata:
  - repository and commit
  - file path
  - symbol name and type
  - language
  - line range
  - imports and related symbols
  - parent/child relationships
- Chunk Markdown, configuration, API specifications, and test files appropriately.
- Store raw ingestion metadata and indexing status.
- Make indexing incremental using file hashes and commit comparisons.

## Deliverables

- Repository indexing worker.
- Parser/chunker library with unit tests for representative files.
- Indexing status API and progress events.
- Re-index and incremental-index commands.

## Exit criteria

- Indexing the same commit twice does not duplicate content.
- Every retrieved chunk can be traced to an exact file and line range.
- A failed file does not make the whole repository indexing job fail silently.
