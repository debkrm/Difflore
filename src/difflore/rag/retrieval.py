"""Hybrid retrieval service, reranking, deduplication, and citation-aware context builder."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import asdict, dataclass, replace
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from difflore.core.config import Settings, get_settings
from difflore.core.errors import NotFoundError, ServiceUnavailableError, ValidationError
from difflore.core.redis_client import CacheStore
from difflore.db.models import Branch, CodeChunk, Repository
from difflore.rag.context import format_numbered_lines
from difflore.rag.embeddings import EmbeddingAdapter
from difflore.rag.qdrant_store import (
    QdrantChunkStore,
    RetrievalFilters,
    RetrievalMode,
    RetrievedChunk,
    tokenize_for_bm25,
)
from difflore.tools.base import redact_secrets

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ChunkCitation:
    """Canonical source citation attached to assembled RAG context."""

    chunk_id: str
    repository: str
    branch: str
    commit_sha: str
    file_path: str
    symbol_name: str
    symbol_type: str
    start_line: int
    end_line: int
    score: float


@dataclass(frozen=True)
class AssembledContext:
    """Budget-enforced context string paired with structured citations."""

    context_text: str
    citations: list[ChunkCitation]
    total_chars: int
    dropped_chunks: int


@dataclass(frozen=True)
class SearchResult:
    """Complete retrieval output returned to callers and API endpoints."""

    query: str
    mode: RetrievalMode
    results: list[RetrievedChunk]
    assembled: AssembledContext
    cached: bool = False


class Reranker(Protocol):
    """Shared interface for lexical and neural cross-encoder rerankers."""

    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        """Re-score and sort candidate chunks by relevance to query."""


class SimpleLexicalReranker:
    """Lightweight reranker boosting exact symbol, filename, and literal query matches."""

    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not candidates:
            return []
        q_low = query.strip().lower()
        q_tokens = set(tokenize_for_bm25(query))
        reranked: list[RetrievedChunk] = []

        for item in candidates:
            bonus = 0.0
            sym_low = item.symbol_name.lower()
            path_low = item.file_path.lower()
            content_low = item.content.lower()

            if sym_low and (sym_low == q_low or sym_low in q_low or q_low in sym_low):
                bonus += 0.50
            if path_low and (path_low in q_low or q_low in path_low):
                bonus += 0.35
            if q_low and len(q_low) >= 4 and q_low in content_low:
                bonus += 0.30

            if q_tokens:
                doc_tokens = set(tokenize_for_bm25(f"{sym_low} {path_low} {content_low}"))
                overlap = len(q_tokens & doc_tokens) / len(q_tokens)
                bonus += 0.25 * overlap

            reranked.append(
                RetrievedChunk(
                    chunk_id=item.chunk_id,
                    repository_id=item.repository_id,
                    repo_full_name=item.repo_full_name,
                    branch_id=item.branch_id,
                    branch_name=item.branch_name,
                    commit_sha=item.commit_sha,
                    file_path=item.file_path,
                    symbol_name=item.symbol_name,
                    symbol_type=item.symbol_type,
                    language=item.language,
                    start_line=item.start_line,
                    end_line=item.end_line,
                    content=item.content,
                    score=round(item.score + bonus, 6),
                    source_mode=item.source_mode,
                )
            )

        reranked.sort(key=lambda c: c.score, reverse=True)
        return reranked


_VALID_TRUNCATION_POLICIES = frozenset({"head_chars_with_header", "head_chars_only"})


class CrossEncoderReranker:
    """Neural cross-encoder reranker with explicit sequence length and truncation policy."""

    def __init__(
        self,
        model_name: str = "cross-encoder/ms-marco-MiniLM-L6-v2",
        *,
        revision: str = "unspecified",
        max_length: int = 512,
        max_input_chars: int = 2000,
        truncation_policy: str = "head_chars_with_header",
        batch_size: int = 32,
        device: str | None = None,
    ) -> None:
        if max_length < 16:
            raise ValidationError("max_length must be >= 16", details={"max_length": max_length})
        if max_input_chars < 64:
            raise ValidationError(
                "max_input_chars must be >= 64",
                details={"max_input_chars": max_input_chars},
            )
        if truncation_policy not in _VALID_TRUNCATION_POLICIES:
            raise ValidationError(
                f"Unsupported truncation_policy: {truncation_policy}",
                details={
                    "truncation_policy": truncation_policy,
                    "supported": sorted(_VALID_TRUNCATION_POLICIES),
                },
            )
        self.model_name = model_name
        self.revision = revision
        self.max_length = max_length
        self.max_input_chars = max_input_chars
        self.truncation_policy = truncation_policy
        self.batch_size = batch_size
        self.device = device
        self._model: Any | None = None

    def config_metadata(self) -> dict[str, Any]:
        """Return canonical reranker configuration and truncation policy metadata."""
        return {
            "reranker_type": "cross_encoder",
            "model_name": self.model_name,
            "revision": self.revision,
            "max_length": self.max_length,
            "max_input_chars": self.max_input_chars,
            "truncation_policy": self.truncation_policy,
        }

    def format_candidate(self, item: RetrievedChunk) -> str:
        """Format and truncate a candidate chunk according to the configured truncation policy."""
        if self.truncation_policy == "head_chars_with_header":
            raw = f"{item.symbol_name} ({item.symbol_type}) in {item.file_path}\n{item.content}"
        else:
            raw = item.content
        return raw[: self.max_input_chars]

    def _get_model(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import CrossEncoder
            except ImportError as exc:
                raise ServiceUnavailableError(
                    "sentence-transformers is not installed; install difflore[ml]",
                    details={"reranker_model": self.model_name},
                ) from exc
            kwargs: dict[str, Any] = {"max_length": self.max_length}
            if self.device is not None:
                kwargs["device"] = self.device
            rev = (self.revision or "").strip()
            if rev and rev != "unspecified":
                kwargs["revision"] = rev
            self._model = CrossEncoder(self.model_name, **kwargs)
        return self._model

    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not candidates:
            return []
        model = self._get_model()
        pairs = [(query, self.format_candidate(item)) for item in candidates]
        raw_scores = model.predict(
            pairs,
            batch_size=self.batch_size,
            show_progress_bar=False,
        )
        scored: list[tuple[float, int, RetrievedChunk]] = []
        for idx, (item, raw_score) in enumerate(zip(candidates, raw_scores, strict=True)):
            score_val = float(raw_score)
            scored.append((score_val, -idx, replace(item, score=round(score_val, 6))))
        scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        return [entry[2] for entry in scored]


def deduplicate_overlapping_chunks(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Drop lower-scoring chunks whose line ranges overlap an already selected chunk."""
    kept: list[RetrievedChunk] = []
    for cand in chunks:
        overlaps = False
        for existing in kept:
            if (
                existing.repository_id == cand.repository_id
                and existing.commit_sha == cand.commit_sha
                and existing.file_path == cand.file_path
                and not (cand.end_line < existing.start_line or cand.start_line > existing.end_line)
            ):
                overlaps = True
                break
        if not overlaps:
            kept.append(cand)
    return kept


def assemble_context(
    chunks: list[RetrievedChunk],
    *,
    char_budget: int = 16000,
    include_line_numbers: bool = True,
    canonical_citations: bool = False,
    redact_content: bool = False,
) -> AssembledContext:
    """Format retrieved chunks with citations and line numbers while enforcing char budget."""
    parts: list[str] = []
    citations: list[ChunkCitation] = []
    used_chars = 0
    dropped = 0

    for chunk in chunks:
        repo_label = chunk.repo_full_name or chunk.repository_id
        raw_content = redact_secrets(chunk.content) if redact_content else chunk.content
        body = (
            format_numbered_lines(raw_content, start_line=chunk.start_line)[0]
            if include_line_numbers
            else raw_content
        )
        if canonical_citations:
            short_sha = (chunk.commit_sha or "HEAD")[:8]
            header = (
                f"### [{repo_label}@{short_sha}:{chunk.file_path}"
                f"#L{chunk.start_line}-L{chunk.end_line}] "
                f"({chunk.symbol_name}, {chunk.symbol_type})"
            )
            block = f"{header}\n{body}"
        else:
            commit_short = chunk.commit_sha[:12] if chunk.commit_sha else "unknown"
            header = (
                f"[{repo_label}@{commit_short}] "
                f"{chunk.file_path}:{chunk.start_line}-{chunk.end_line} "
                f"({chunk.symbol_name}, {chunk.symbol_type})"
            )
            block = f"{header}\n```{chunk.language}\n{body}\n```"

        sep_len = 2 if parts else 0
        if used_chars + sep_len + len(block) > char_budget:
            if not parts and char_budget >= 200:
                if canonical_citations:
                    max_content = max(60, char_budget - len(header) - 20)
                    trimmed = body[:max_content].rstrip()
                    block = f"{header}\n{trimmed}\n... (truncated)"
                else:
                    max_content = max(60, char_budget - len(header) - len(chunk.language) - 28)
                    trimmed = body[:max_content].rstrip()
                    block = f"{header}\n```{chunk.language}\n{trimmed}\n... (truncated)\n```"
            else:
                dropped += 1
                continue
        parts.append(block)
        used_chars += sep_len + len(block)
        citations.append(
            ChunkCitation(
                chunk_id=chunk.chunk_id,
                repository=repo_label,
                branch=chunk.branch_name,
                commit_sha=chunk.commit_sha,
                file_path=chunk.file_path,
                symbol_name=chunk.symbol_name,
                symbol_type=chunk.symbol_type,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                score=chunk.score,
            )
        )

    context_text = "\n\n".join(parts)
    return AssembledContext(
        context_text=context_text,
        citations=citations,
        total_chars=len(context_text),
        dropped_chunks=dropped,
    )


class RetrievalService:
    """Coordinates chunk embedding sync, Qdrant hybrid search, reranking, and caching."""

    def __init__(
        self,
        store: QdrantChunkStore,
        embedder: EmbeddingAdapter,
        *,
        cache: CacheStore | None = None,
        reranker: Reranker | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.cache = cache
        self.reranker = reranker or SimpleLexicalReranker()
        self.settings = settings or get_settings()

    def sync_repository_chunks(
        self,
        session: Session,
        repository_id: uuid.UUID,
        *,
        branch_id: uuid.UUID | None = None,
        batch_size: int = 64,
    ) -> int:
        """Embed and upsert persisted PostgreSQL CodeChunk rows into Qdrant."""
        repo = session.get(Repository, repository_id)
        if repo is None:
            raise NotFoundError(
                "Repository not found", details={"repository_id": str(repository_id)}
            )

        branches = list(
            session.scalars(select(Branch).where(Branch.repository_id == repo.id)).all()
        )
        branch_names = {str(b.id): b.name for b in branches}

        stmt = select(CodeChunk).where(CodeChunk.repository_id == repo.id)
        if branch_id is not None:
            stmt = stmt.where(CodeChunk.branch_id == branch_id)
        stmt = stmt.order_by(CodeChunk.file_path.asc(), CodeChunk.chunk_index.asc())
        chunks = list(session.scalars(stmt).all())
        if not chunks:
            return 0

        self.store.delete_repository_branch(
            str(repo.id),
            branch_id=str(branch_id) if branch_id is not None else None,
        )

        total_upserted = 0
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            texts = [
                f"{c.symbol_name} ({c.symbol_type}) in {c.file_path}\n{c.content}" for c in batch
            ]
            vectors = self.embedder.embed_documents(texts)
            total_upserted += self.store.upsert_chunks(
                batch,
                vectors,
                repo_full_name=repo.full_name,
                branch_names=branch_names,
            )
        self._bump_cache_generation(str(repo.id))
        return total_upserted

    def _get_cache_generation(self, repository_id: str | None) -> int:
        if self.cache is None:
            return 0
        key = f"ret_gen:{repository_id or 'all'}"
        try:
            val = self.cache.get_json(key)
            return int(val) if isinstance(val, int) else 0
        except Exception:
            return 0

    def _bump_cache_generation(self, repository_id: str) -> None:
        if self.cache is None:
            return
        ttl = max(self.settings.retrieval_cache_ttl_seconds, 86400)
        for key in (f"ret_gen:{repository_id}", "ret_gen:all"):
            try:
                cur = self.cache.get_json(key)
                nxt = (int(cur) if isinstance(cur, int) else 0) + 1
                self.cache.set_json(key, nxt, ttl_seconds=ttl)
            except Exception:
                logger.debug("Skipping retrieval generation bump on Redis error")

    def _reranker_cache_identity(self) -> dict[str, Any]:
        meta_fn = getattr(self.reranker, "config_metadata", None)
        if callable(meta_fn):
            return dict(meta_fn())
        return {"reranker_type": type(self.reranker).__name__}

    def _retrieval_cache_key(
        self,
        query: str,
        mode: RetrievalMode,
        top_k: int,
        rerank: bool,
        char_budget: int,
        filters: RetrievalFilters | None,
        *,
        include_line_numbers: bool = True,
    ) -> str:
        repo_id = filters.repository_id if filters else None
        payload = {
            "q": query,
            "mode": mode,
            "top_k": top_k,
            "rerank": rerank,
            "reranker": self._reranker_cache_identity() if rerank else None,
            "char_budget": char_budget,
            "filters": asdict(filters) if filters else None,
            "model": self.embedder.model_name,
            "numbered": include_line_numbers,
            "gen": self._get_cache_generation(repo_id),
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        return f"ret:{digest}"

    def search(
        self,
        query: str,
        *,
        mode: RetrievalMode = "hybrid",
        top_k: int | None = None,
        rerank: bool = True,
        char_budget: int | None = None,
        filters: RetrievalFilters | None = None,
        include_line_numbers: bool = True,
    ) -> SearchResult:
        """Search indexed chunks using vector, lexical, or hybrid mode."""
        resolved_top_k = top_k or self.settings.retrieval_default_top_k
        resolved_budget = char_budget or self.settings.retrieval_context_char_budget
        cache_ttl = self.settings.retrieval_cache_ttl_seconds
        cache_key = self._retrieval_cache_key(
            query,
            mode,
            resolved_top_k,
            rerank,
            resolved_budget,
            filters,
            include_line_numbers=include_line_numbers,
        )

        if self.cache is not None and cache_ttl > 0:
            try:
                cached_data: dict[str, Any] | None = self.cache.get_json(cache_key)
                if cached_data is not None:
                    results = [RetrievedChunk(**item) for item in cached_data["results"]]
                    citations = [ChunkCitation(**c) for c in cached_data["citations"]]
                    assembled = AssembledContext(
                        context_text=cached_data["context_text"],
                        citations=citations,
                        total_chars=cached_data["total_chars"],
                        dropped_chunks=cached_data["dropped_chunks"],
                    )
                    return SearchResult(
                        query=query,
                        mode=mode,
                        results=results,
                        assembled=assembled,
                        cached=True,
                    )
            except Exception:
                logger.debug("Skipping retrieval cache read on Redis error")

        query_vec = None if mode == "lexical" else self.embedder.embed_query(query)
        candidate_k = max(resolved_top_k * 2, resolved_top_k + 4) if rerank else resolved_top_k
        raw_hits = self.store.search(
            query,
            query_vec,
            mode=mode,
            top_k=candidate_k,
            filters=filters,
        )

        ranked = self.reranker.rerank(query, raw_hits) if rerank else raw_hits
        deduped = deduplicate_overlapping_chunks(ranked)[:resolved_top_k]
        assembled = assemble_context(
            deduped,
            char_budget=resolved_budget,
            include_line_numbers=include_line_numbers,
        )

        if self.cache is not None and cache_ttl > 0:
            try:
                self.cache.set_json(
                    cache_key,
                    {
                        "results": [asdict(r) for r in deduped],
                        "citations": [asdict(c) for c in assembled.citations],
                        "context_text": assembled.context_text,
                        "total_chars": assembled.total_chars,
                        "dropped_chunks": assembled.dropped_chunks,
                    },
                    ttl_seconds=cache_ttl,
                )
            except Exception:
                logger.debug("Skipping retrieval cache write on Redis error")

        return SearchResult(
            query=query,
            mode=mode,
            results=deduped,
            assembled=assembled,
            cached=False,
        )
