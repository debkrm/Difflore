"""Retrieval benchmark runner for Milestone 3 evaluation."""

from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from difflore.db.models import CodeChunk
from difflore.rag.chunker import chunk_file
from difflore.rag.embeddings import EmbeddingAdapter, HashEmbeddingAdapter
from difflore.rag.filters import compute_sha256, detect_language, should_ignore_path
from difflore.rag.qdrant_store import QdrantChunkStore, RetrievalMode
from difflore.rag.retrieval import RetrievalService


@dataclass(frozen=True)
class BenchmarkModeMetrics:
    """Aggregate retrieval metrics for a single search mode."""

    mode: RetrievalMode
    total_cases: int
    recall_at_k: float
    mrr: float
    exact_symbol_hit_rate: float


def load_benchmark_cases(dataset_path: Path) -> list[dict[str, Any]]:
    """Load retrieval benchmark cases from JSON."""
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    return list(data.get("cases", []))


_EVAL_EXCLUDED_PREFIXES = (
    ".agents/",
    ".freebuff/",
    "evals/",
    "tests/",
    "docs/m03-retrieval-benchmark.md",
)


def _list_eval_candidate_files(repo_root: Path) -> list[Path]:
    """Return git-tracked paths (or walk repo_root) excluding benchmark/review/test files."""
    candidates: list[Path]
    if (repo_root / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        candidates = [repo_root / p for p in proc.stdout.split("\0") if p]
    else:
        candidates = sorted(repo_root.rglob("*"))

    filtered: list[Path] = []
    for abs_path in candidates:
        if not abs_path.is_file() or abs_path.is_symlink():
            continue
        rel_posix = abs_path.relative_to(repo_root).as_posix()
        if any(
            rel_posix == prefix or rel_posix.startswith(prefix)
            for prefix in _EVAL_EXCLUDED_PREFIXES
        ):
            continue
        filtered.append(abs_path)
    return sorted(filtered)


def build_repo_chunks_for_eval(repo_root: Path) -> list[CodeChunk]:
    """Chunk controlled repository source/doc files into in-memory CodeChunk objects."""
    repo_id = uuid.uuid4()
    branch_id = uuid.uuid4()
    file_id = uuid.uuid4()
    chunks: list[CodeChunk] = []

    for abs_path in _list_eval_candidate_files(repo_root):
        rel_path = abs_path.relative_to(repo_root)
        ignored, _ = should_ignore_path(
            rel_path,
            max_size_bytes=512_000,
            file_size=abs_path.stat().st_size,
        )
        if ignored:
            continue
        raw = abs_path.read_bytes()
        ignored_bin, _ = should_ignore_path(
            rel_path,
            max_size_bytes=512_000,
            file_size=len(raw),
            sample_bytes=raw[:4096],
        )
        if ignored_bin:
            continue
        candidates = chunk_file(rel_path, raw)
        rel_posix = rel_path.as_posix()
        lang = detect_language(rel_path)
        for idx, cand in enumerate(candidates):
            chunks.append(
                CodeChunk(
                    id=uuid.uuid4(),
                    indexed_file_id=file_id,
                    repository_id=repo_id,
                    branch_id=branch_id,
                    commit_sha="eval-head",
                    file_path=rel_posix,
                    chunk_index=idx,
                    symbol_name=cand.symbol_name,
                    symbol_type=cand.symbol_type,
                    language=lang,
                    start_line=cand.start_line,
                    end_line=cand.end_line,
                    content=cand.content,
                    content_sha256=compute_sha256(cand.content.encode("utf-8")),
                    imports_json=cand.imports,
                    related_symbols_json=cand.related_symbols,
                    metadata_json=cand.metadata,
                )
            )
    return chunks


def evaluate_retrieval_modes(
    repo_root: Path,
    dataset_path: Path,
    *,
    top_k: int = 5,
    embedder: EmbeddingAdapter | None = None,
) -> dict[str, BenchmarkModeMetrics]:
    """Run benchmark cases across vector, lexical, and hybrid modes."""
    resolved_embedder = embedder or HashEmbeddingAdapter(dimension=384)
    qdrant = QdrantClient(":memory:")
    store = QdrantChunkStore(
        qdrant,
        collection_name="eval_chunks",
        embedding_dimension=resolved_embedder.dimension,
    )
    chunks = build_repo_chunks_for_eval(repo_root)
    texts = [f"{c.symbol_name} ({c.symbol_type}) in {c.file_path}\n{c.content}" for c in chunks]
    vectors = resolved_embedder.embed_documents(texts)
    store.upsert_chunks(chunks, vectors, repo_full_name="debkrm/Difflore", branch_names={})

    service = RetrievalService(store=store, embedder=resolved_embedder)
    cases = load_benchmark_cases(dataset_path)

    metrics: dict[str, BenchmarkModeMetrics] = {}
    for mode in ("vector", "lexical", "hybrid"):
        hits = 0
        rr_sum = 0.0
        sym_cases = 0
        sym_hits = 0

        for case in cases:
            res = service.search(case["query"], mode=mode, top_k=top_k, rerank=True)
            expected_files = set(case.get("expected_files", []))
            expected_syms = set(case.get("expected_symbols", []))

            retrieved_files = [r.file_path for r in res.results]
            matched_rank: int | None = None
            for rank, path in enumerate(retrieved_files, start=1):
                if path in expected_files:
                    matched_rank = rank
                    break
            if matched_rank is not None:
                hits += 1
                rr_sum += 1.0 / matched_rank

            if case.get("category") == "exact_function_lookup" and expected_syms:
                sym_cases += 1
                retrieved_syms = {r.symbol_name for r in res.results}
                if retrieved_syms & expected_syms:
                    sym_hits += 1

        total = max(1, len(cases))
        metrics[mode] = BenchmarkModeMetrics(
            mode=mode,
            total_cases=len(cases),
            recall_at_k=round(hits / total, 4),
            mrr=round(rr_sum / total, 4),
            exact_symbol_hit_rate=round(sym_hits / max(1, sym_cases), 4),
        )
    return metrics
