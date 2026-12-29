"""Qdrant vector + BM25 sparse hybrid store for indexed code and documentation chunks."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Literal

from qdrant_client import QdrantClient, models

from difflore.core.errors import ValidationError
from difflore.db.models import CodeChunk

RetrievalMode = Literal["vector", "lexical", "hybrid"]
RetrievalStrategy = Literal[
    "bm25_only",
    "vector_only",
    "hybrid_rrf",
    "hybrid_weighted",
    "bm25_candidates_vector_rescore",
]
_VALID_STRATEGIES = frozenset(
    {
        "bm25_only",
        "vector_only",
        "hybrid_rrf",
        "hybrid_weighted",
        "bm25_candidates_vector_rescore",
    }
)

_META_COLLECTION_NAME = "_difflore_collection_metadata"
_DISTANCE_METRICS: dict[str, models.Distance] = {
    "cosine": models.Distance.COSINE,
    "dot": models.Distance.DOT,
    "euclid": models.Distance.EUCLID,
}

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


@dataclass(frozen=True)
class ExperimentCollectionConfig:
    """Canonical experiment configuration used to fingerprint Qdrant collections."""

    model_name: str
    revision: str
    dimension: int
    prefix_config: dict[str, str]
    corpus_snapshot: str
    chunking_config: dict[str, Any]
    parser_version: str
    normalization: bool = True
    distance_metric: str = "cosine"

    def __post_init__(self) -> None:
        normalized = self.distance_metric.strip().lower()
        if normalized not in _DISTANCE_METRICS:
            raise ValidationError(
                f"Unsupported distance_metric: {self.distance_metric}",
                details={
                    "distance_metric": self.distance_metric,
                    "supported": sorted(_DISTANCE_METRICS.keys()),
                },
            )
        object.__setattr__(self, "distance_metric", normalized)

    def to_dict(self) -> dict[str, Any]:
        """Return a canonical JSON-serializable dictionary of the experiment config."""
        return {
            "model_name": self.model_name,
            "revision": self.revision,
            "dimension": self.dimension,
            "prefix_config": dict(sorted(self.prefix_config.items())),
            "corpus_snapshot": self.corpus_snapshot,
            "chunking_config": self.chunking_config,
            "parser_version": self.parser_version,
            "normalization": self.normalization,
            "distance_metric": self.distance_metric,
        }

    def fingerprint(self) -> str:
        """Compute deterministic SHA-256 prefix for the canonical experiment configuration."""
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def collection_name(self, prefix: str = "difflore_exp") -> str:
        """Build a collection ID from the experiment fingerprint."""
        return f"{prefix}_{self.fingerprint()}"


class QdrantChunkStore:
    """Manages Qdrant collection schema, chunk upserts, and vector/lexical/hybrid queries."""

    def __init__(
        self,
        client: QdrantClient,
        *,
        collection_name: str | None = None,
        embedding_dimension: int | None = None,
        distance_metric: str | None = None,
        collection_metadata: dict[str, Any] | None = None,
        experiment_config: ExperimentCollectionConfig | None = None,
    ) -> None:
        self.client = client
        self.experiment_config = experiment_config
        if experiment_config is not None:
            if (
                embedding_dimension is not None
                and embedding_dimension != experiment_config.dimension
            ):
                raise ValidationError(
                    "Explicit embedding_dimension conflicts with experiment_config.dimension",
                    details={
                        "embedding_dimension": embedding_dimension,
                        "experiment_dimension": experiment_config.dimension,
                    },
                )
            resolved_metric = (
                distance_metric.strip().lower()
                if distance_metric is not None
                else experiment_config.distance_metric
            )
            if resolved_metric != experiment_config.distance_metric:
                raise ValidationError(
                    "Explicit distance_metric conflicts with experiment_config.distance_metric",
                    details={
                        "distance_metric": resolved_metric,
                        "experiment_distance_metric": experiment_config.distance_metric,
                    },
                )
            self.collection_name = (
                collection_name
                if collection_name is not None
                else experiment_config.collection_name()
            )
            self.embedding_dimension = experiment_config.dimension
            self.distance_metric = experiment_config.distance_metric
        else:
            self.collection_name = (
                collection_name if collection_name is not None else "difflore_chunks"
            )
            self.embedding_dimension = (
                embedding_dimension if embedding_dimension is not None else 384
            )
            resolved_metric = (distance_metric or "cosine").strip().lower()
            if resolved_metric not in _DISTANCE_METRICS:
                raise ValidationError(
                    f"Unsupported distance_metric: {resolved_metric}",
                    details={
                        "distance_metric": resolved_metric,
                        "supported": sorted(_DISTANCE_METRICS.keys()),
                    },
                )
            self.distance_metric = resolved_metric

        self.collection_metadata: dict[str, Any] | None = (
            collection_metadata
            if collection_metadata is not None
            else (experiment_config.to_dict() if experiment_config is not None else None)
        )

    @staticmethod
    def _metadata_point_id(collection_name: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"difflore:collection:{collection_name}"))

    def _read_persisted_metadata(self) -> dict[str, Any] | None:
        if not self.client.collection_exists(_META_COLLECTION_NAME):
            return None
        points = self.client.retrieve(
            collection_name=_META_COLLECTION_NAME,
            ids=[self._metadata_point_id(self.collection_name)],
            with_payload=True,
        )
        if not points:
            return None
        payload = dict(points[0].payload or {})
        meta = payload.get("metadata")
        return dict(meta) if isinstance(meta, dict) else None

    def _write_persisted_metadata(self, metadata: dict[str, Any]) -> None:
        if not self.client.collection_exists(_META_COLLECTION_NAME):
            self.client.create_collection(
                collection_name=_META_COLLECTION_NAME,
                vectors_config={
                    "meta": models.VectorParams(size=1, distance=models.Distance.COSINE)
                },
            )
        self.client.upsert(
            collection_name=_META_COLLECTION_NAME,
            points=[
                models.PointStruct(
                    id=self._metadata_point_id(self.collection_name),
                    vector={"meta": [0.0]},
                    payload={
                        "collection_name": self.collection_name,
                        "metadata": metadata,
                    },
                )
            ],
        )

    def get_collection_metadata(self) -> dict[str, Any] | None:
        """Return persisted experiment/collection metadata for this collection, if any."""
        persisted = self._read_persisted_metadata()
        return persisted if persisted is not None else self.collection_metadata

    def ensure_collection(self) -> None:
        """Create Qdrant collection with dense + BM25 sparse vectors if missing."""
        qdrant_distance = _DISTANCE_METRICS[self.distance_metric]
        if self.client.collection_exists(self.collection_name):
            info = self.client.get_collection(self.collection_name)
            vectors = getattr(getattr(info.config, "params", None), "vectors", None)
            if isinstance(vectors, dict) and "dense" in vectors:
                dense_cfg = vectors["dense"]
                if dense_cfg.size != self.embedding_dimension:
                    raise ValidationError(
                        "Qdrant collection embedding dimension mismatch",
                        details={
                            "collection_name": self.collection_name,
                            "expected_dimension": self.embedding_dimension,
                            "existing_dimension": dense_cfg.size,
                        },
                    )
                if dense_cfg.distance != qdrant_distance:
                    raise ValidationError(
                        "Qdrant collection distance metric mismatch",
                        details={
                            "collection_name": self.collection_name,
                            "expected_distance": self.distance_metric,
                            "existing_distance": str(dense_cfg.distance),
                        },
                    )
            if self.collection_metadata is not None:
                existing_meta = self._read_persisted_metadata()
                if existing_meta is None:
                    raise ValidationError(
                        "Existing Qdrant collection has no persisted experiment metadata",
                        details={"collection_name": self.collection_name},
                    )
                if existing_meta != self.collection_metadata:
                    raise ValidationError(
                        "Qdrant collection metadata mismatch; incompatible experiment configs",
                        details={
                            "collection_name": self.collection_name,
                            "existing_metadata": existing_meta,
                            "new_metadata": self.collection_metadata,
                        },
                    )
            return

        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config={
                "dense": models.VectorParams(
                    size=self.embedding_dimension,
                    distance=qdrant_distance,
                )
            },
            sparse_vectors_config={
                "bm25": models.SparseVectorParams(modifier=models.Modifier.IDF),
            },
        )
        if self.collection_metadata is not None:
            self._write_persisted_metadata(self.collection_metadata)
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

    @staticmethod
    def _normalize_scores(chunks: list[RetrievedChunk]) -> dict[str, float]:
        if not chunks:
            return {}
        scores = [c.score for c in chunks]
        lo = min(scores)
        hi = max(scores)
        if hi == lo:
            return {c.chunk_id: (1.0 if hi > 0.0 else 0.0) for c in chunks}
        span = hi - lo
        return {c.chunk_id: (c.score - lo) / span for c in chunks}

    def _dense_similarity(self, query_vec: list[float], doc_vec: list[float]) -> float:
        if self.distance_metric == "dot":
            return sum(a * b for a, b in zip(query_vec, doc_vec, strict=True))
        if self.distance_metric == "euclid":
            return -math.sqrt(sum((a - b) ** 2 for a, b in zip(query_vec, doc_vec, strict=True)))
        dot = sum(a * b for a, b in zip(query_vec, doc_vec, strict=True))
        q_norm = math.sqrt(sum(a * a for a in query_vec))
        d_norm = math.sqrt(sum(b * b for b in doc_vec))
        if q_norm == 0.0 or d_norm == 0.0:
            return 0.0
        return dot / (q_norm * d_norm)

    def search_strategy(
        self,
        query_text: str,
        query_vector: list[float] | None,
        *,
        strategy: RetrievalStrategy = "hybrid_rrf",
        top_k: int = 8,
        candidate_k: int = 16,
        vector_weight: float = 0.5,
        bm25_weight: float = 0.5,
        filters: RetrievalFilters | None = None,
    ) -> list[RetrievedChunk]:
        """Execute one of the 5 PR2 retrieval/fusion strategies."""
        if strategy not in _VALID_STRATEGIES:
            raise ValidationError(
                f"Unsupported retrieval strategy: {strategy}",
                details={"strategy": strategy},
            )
        if strategy != "bm25_only" and query_vector is None:
            raise ValidationError(
                f"query_vector is required for strategy '{strategy}'",
                details={"strategy": strategy},
            )

        if strategy == "bm25_only":
            return self.search(query_text, None, mode="lexical", top_k=top_k, filters=filters)
        if strategy == "vector_only":
            return self.search(
                query_text, query_vector, mode="vector", top_k=top_k, filters=filters
            )
        if strategy == "hybrid_rrf":
            return self.search(
                query_text, query_vector, mode="hybrid", top_k=top_k, filters=filters
            )

        assert query_vector is not None

        if strategy == "hybrid_weighted":
            if vector_weight < 0.0 or bm25_weight < 0.0 or (vector_weight + bm25_weight) <= 0.0:
                raise ValidationError(
                    "vector_weight and bm25_weight must be non-negative with positive sum",
                    details={"vector_weight": vector_weight, "bm25_weight": bm25_weight},
                )
            total_w = vector_weight + bm25_weight
            w_vec = vector_weight / total_w
            w_bm25 = bm25_weight / total_w

            pool_k = max(candidate_k, top_k * 2)
            bm25_hits = self.search(query_text, None, mode="lexical", top_k=pool_k, filters=filters)
            vec_hits = self.search(
                query_text, query_vector, mode="vector", top_k=pool_k, filters=filters
            )
            norm_bm25 = self._normalize_scores(bm25_hits)
            norm_vec = self._normalize_scores(vec_hits)

            by_id: dict[str, RetrievedChunk] = {}
            for chunk in bm25_hits:
                by_id[chunk.chunk_id] = chunk
            for chunk in vec_hits:
                by_id.setdefault(chunk.chunk_id, chunk)

            fused: list[RetrievedChunk] = []
            for cid, chunk in by_id.items():
                score = w_vec * norm_vec.get(cid, 0.0) + w_bm25 * norm_bm25.get(cid, 0.0)
                fused.append(replace(chunk, score=round(score, 6), source_mode="hybrid"))
            fused.sort(key=lambda c: (-c.score, c.chunk_id))
            return fused[:top_k]

        if strategy == "bm25_candidates_vector_rescore":
            pool_k = max(candidate_k, top_k)
            candidates = self.search(
                query_text, None, mode="lexical", top_k=pool_k, filters=filters
            )
            if not candidates:
                return []
            records = self.client.retrieve(
                collection_name=self.collection_name,
                ids=[c.chunk_id for c in candidates],
                with_vectors=["dense"],
                with_payload=False,
            )
            vec_by_id: dict[str, list[float]] = {}
            for rec in records:
                raw_vec = rec.vector
                if isinstance(raw_vec, dict) and "dense" in raw_vec:
                    vec_by_id[str(rec.id)] = [float(x) for x in raw_vec["dense"]]
                elif isinstance(raw_vec, list):
                    vec_by_id[str(rec.id)] = [float(x) for x in raw_vec]

            rescored: list[tuple[float, int, RetrievedChunk]] = []
            for bm25_rank, cand in enumerate(candidates):
                doc_vec = vec_by_id.get(cand.chunk_id)
                dense_score = (
                    self._dense_similarity(query_vector, doc_vec)
                    if doc_vec is not None
                    else float("-inf")
                )
                rescored.append(
                    (
                        dense_score,
                        -bm25_rank,
                        replace(cand, score=round(dense_score, 6), source_mode="hybrid"),
                    )
                )
            rescored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return [item[2] for item in rescored[:top_k]]
