"""Qdrant vector + BM25 sparse hybrid store for indexed code and documentation chunks."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from qdrant_client import QdrantClient, models

from difflore.db.models import CodeChunk

RetrievalMode = Literal["vector", "lexical", "hybrid"]

_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class RetrievalFilters:
    """Metadata filters applied during Qdrant retrieval."""

    repository_id: str | None = None
    branch_id: str | None = None
    branch_name: str | None = None
    language: str | None = None
    file_path_prefix: str | None = None
    symbol_name: str | None = None
    symbol_type: str | None = None


@dataclass(frozen=True)
class RetrievedChunk:
    """Chunk returned from vector, lexical, or hybrid Qdrant search."""

    chunk_id: str
    repository_id: str
    repo_full_name: str
    branch_id: str
    branch_name: str
    commit_sha: str
    file_path: str
    symbol_name: str
    symbol_type: str
    language: str
    start_line: int
    end_line: int
    content: str
    score: float
    source_mode: RetrievalMode


def tokenize_for_bm25(text: str) -> list[str]:
    """Tokenize code/docs preserving exact identifiers plus camelCase/snake_case subtokens."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        low = raw.lower()
        tokens.append(low)
        for ident in _IDENT_RE.findall(raw):
            ident_low = ident.lower()
            if ident_low != low:
                tokens.append(ident_low)
            split_camel = _CAMEL_RE.sub(r"\1 \2", ident).lower()
            for part in re.split(r"[_\s]+", split_camel):
                if part and part != ident_low:
                    tokens.append(part)
    return tokens


def build_bm25_sparse_vector(text: str) -> models.SparseVector:
    """Build deterministic term-frequency sparse vector for Qdrant IDF/BM25 scoring."""
    counts = Counter(tokenize_for_bm25(text))
    if not counts:
        return models.SparseVector(indices=[], values=[])

    index_weights: dict[int, float] = {}
    for term, tf in counts.items():
        digest = hashlib.blake2b(term.encode("utf-8"), digest_size=4).digest()
        idx = int.from_bytes(digest, "big") & 0x7FFFFFFF
        index_weights[idx] = index_weights.get(idx, 0.0) + float(tf)

    sorted_items = sorted(index_weights.items())
    return models.SparseVector(
        indices=[i for i, _ in sorted_items],
        values=[v for _, v in sorted_items],
    )


class QdrantChunkStore:
    """Manages Qdrant collection schema, chunk upserts, and vector/lexical/hybrid queries."""

    def __init__(
        self,
        client: QdrantClient,
        *,
        collection_name: str = "difflore_chunks",
        embedding_dimension: int = 384,
    ) -> None:
        self.client = client
        self.collection_name = collection_name
        self.embedding_dimension = embedding_dimension

    def ensure_collection(self) -> None:
        """Create Qdrant collection with dense + BM25 sparse vectors if missing."""
        if self.client.collection_exists(self.collection_name):
            return

        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config={
                "dense": models.VectorParams(
                    size=self.embedding_dimension,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "bm25": models.SparseVectorParams(modifier=models.Modifier.IDF),
            },
        )
        for field_name in (
            "repository_id",
            "branch_id",
            "branch_name",
            "language",
            "symbol_name",
            "symbol_type",
            "commit_sha",
        ):
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name=field_name,
                field_schema=models.PayloadSchemaType.KEYWORD,
            )
        for text_field in ("content", "file_path"):
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name=text_field,
                field_schema=models.TextIndexParams(
                    type=models.TextIndexType.TEXT,
                    tokenizer=models.TokenizerType.WORD,
                    lowercase=True,
                ),
            )

    def upsert_chunks(
        self,
        chunks: list[CodeChunk],
        vectors: list[list[float]],
        *,
        repo_full_name: str = "",
        branch_names: dict[str, str] | None = None,
    ) -> int:
        """Upsert CodeChunk records with dense embeddings and BM25 sparse vectors."""
        if not chunks:
            return 0
        self.ensure_collection()
        branch_map = branch_names or {}
        points: list[models.PointStruct] = []
        for chunk, vec in zip(chunks, vectors, strict=True):
            branch_id_str = str(chunk.branch_id)
            branch_name = branch_map.get(branch_id_str, "")
            lexical_doc = (
                f"{chunk.symbol_name} {chunk.file_path} {chunk.language} "
                f"{' '.join(chunk.imports_json or [])} {chunk.content}"
            )
            points.append(
                models.PointStruct(
                    id=str(chunk.id),
                    vector={
                        "dense": vec,
                        "bm25": build_bm25_sparse_vector(lexical_doc),
                    },
                    payload={
                        "chunk_id": str(chunk.id),
                        "repository_id": str(chunk.repository_id),
                        "repo_full_name": repo_full_name,
                        "branch_id": branch_id_str,
                        "branch_name": branch_name,
                        "commit_sha": chunk.commit_sha,
                        "file_path": chunk.file_path,
                        "symbol_name": chunk.symbol_name,
                        "symbol_type": chunk.symbol_type,
                        "language": chunk.language,
                        "start_line": chunk.start_line,
                        "end_line": chunk.end_line,
                        "content": chunk.content,
                    },
                )
            )

        self.client.upsert(collection_name=self.collection_name, points=points)
        return len(points)

    def delete_repository_branch(self, repository_id: str, branch_id: str | None = None) -> None:
        """Delete stored Qdrant points for a repository (and optional branch)."""
        if not self.client.collection_exists(self.collection_name):
            return
        must: list[models.Condition] = [
            models.FieldCondition(key="repository_id", match=models.MatchValue(value=repository_id))
        ]
        if branch_id is not None:
            must.append(
                models.FieldCondition(key="branch_id", match=models.MatchValue(value=branch_id))
            )
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(filter=models.Filter(must=must)),
        )

    def _build_filter(self, filters: RetrievalFilters | None) -> models.Filter | None:
        if filters is None:
            return None
        must: list[models.Condition] = []
        mapping = {
            "repository_id": filters.repository_id,
            "branch_id": filters.branch_id,
            "branch_name": filters.branch_name,
            "language": filters.language,
            "symbol_name": filters.symbol_name,
            "symbol_type": filters.symbol_type,
        }
        for key, value in mapping.items():
            if value is not None:
                must.append(models.FieldCondition(key=key, match=models.MatchValue(value=value)))
        return models.Filter(must=must) if must else None

    def search(
        self,
        query_text: str,
        query_vector: list[float] | None,
        *,
        mode: RetrievalMode = "hybrid",
        top_k: int = 8,
        filters: RetrievalFilters | None = None,
    ) -> list[RetrievedChunk]:
        """Execute vector, lexical (BM25), or hybrid RRF search against Qdrant."""
        if not self.client.collection_exists(self.collection_name):
            return []

        q_filter = self._build_filter(filters)
        prefix = filters.file_path_prefix.strip() if filters and filters.file_path_prefix else None
        normalized_dir_prefix = f"{prefix.rstrip('/')}/" if prefix else None
        bm25_query = build_bm25_sparse_vector(query_text)

        def _matches_prefix(file_path: str) -> bool:
            if not prefix:
                return True
            assert normalized_dir_prefix is not None
            return file_path == prefix or file_path.startswith(normalized_dir_prefix)

        def _run_query(limit_val: int) -> list[Any]:
            if mode == "vector":
                if query_vector is None:
                    raise ValueError("query_vector is required for vector search")
                return list(
                    self.client.query_points(
                        collection_name=self.collection_name,
                        query=query_vector,
                        using="dense",
                        query_filter=q_filter,
                        limit=limit_val,
                        with_payload=True,
                    ).points
                )
            if mode == "lexical":
                return list(
                    self.client.query_points(
                        collection_name=self.collection_name,
                        query=bm25_query,
                        using="bm25",
                        query_filter=q_filter,
                        limit=limit_val,
                        with_payload=True,
                    ).points
                )
            if query_vector is None:
                raise ValueError("query_vector is required for hybrid search")
            prefetch_limit = max(limit_val * 2, 20)
            return list(
                self.client.query_points(
                    collection_name=self.collection_name,
                    prefetch=[
                        models.Prefetch(
                            query=query_vector,
                            using="dense",
                            filter=q_filter,
                            limit=prefetch_limit,
                        ),
                        models.Prefetch(
                            query=bm25_query,
                            using="bm25",
                            filter=q_filter,
                            limit=prefetch_limit,
                        ),
                    ],
                    query=models.FusionQuery(fusion=models.Fusion.RRF),
                    limit=limit_val,
                    with_payload=True,
                ).points
            )

        total_points = self.client.count(
            collection_name=self.collection_name,
            count_filter=q_filter,
            exact=True,
        ).count
        fetch_limit = top_k * 4 if prefix else top_k
        max_fetch = max(total_points, top_k)
        results: list[RetrievedChunk] = []

        while True:
            points = _run_query(min(fetch_limit, max_fetch))
            results = []
            for point in points:
                payload: dict[str, Any] = dict(point.payload or {})
                file_path = str(payload.get("file_path", ""))
                if not _matches_prefix(file_path):
                    continue
                results.append(
                    RetrievedChunk(
                        chunk_id=str(payload.get("chunk_id", point.id)),
                        repository_id=str(payload.get("repository_id", "")),
                        repo_full_name=str(payload.get("repo_full_name", "")),
                        branch_id=str(payload.get("branch_id", "")),
                        branch_name=str(payload.get("branch_name", "")),
                        commit_sha=str(payload.get("commit_sha", "")),
                        file_path=file_path,
                        symbol_name=str(payload.get("symbol_name", "")),
                        symbol_type=str(payload.get("symbol_type", "")),
                        language=str(payload.get("language", "")),
                        start_line=int(payload.get("start_line", 1)),
                        end_line=int(payload.get("end_line", 1)),
                        content=str(payload.get("content", "")),
                        score=float(point.score or 0.0),
                        source_mode=mode,
                    )
                )
                if len(results) >= top_k:
                    break

            if (
                not prefix
                or len(results) >= top_k
                or fetch_limit >= max_fetch
                or len(points) < fetch_limit
            ):
                break
            fetch_limit *= 2

        return results
