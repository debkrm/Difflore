"""Embedding adapters and Redis-backed embedding cache for Milestone 3."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx

from difflore.core.config import Settings, get_settings
from difflore.core.errors import ServiceUnavailableError, ValidationError
from difflore.core.redis_client import CacheStore

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class EmbeddingAdapter(ABC):
    """Shared interface for local and optional hosted embedding providers."""

    model_name: str
    dimension: int
    query_prefix: str = ""
    document_prefix: str = ""
    normalization: bool = True
    revision: str = "unspecified"

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate dense embedding vectors for a batch of texts (alias for raw texts)."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate dense embedding vectors for document chunks (applying document_prefix)."""
        if not texts:
            return []
        prefix = getattr(self, "document_prefix", "")
        prefixed = [f"{prefix}{t}" for t in texts] if prefix else texts
        return self.embed_texts(prefixed)

    def embed_query(self, text: str) -> list[float]:
        """Generate a dense embedding vector for a search query (applying query_prefix)."""
        prefix = getattr(self, "query_prefix", "")
        query = f"{prefix}{text}" if prefix else text
        vectors = self.embed_texts([query])
        return vectors[0]

    def prefix_config(self) -> dict[str, str]:
        """Return canonical query/document prefix configuration for fingerprinting."""
        return {
            "query_prefix": getattr(self, "query_prefix", ""),
            "document_prefix": getattr(self, "document_prefix", ""),
        }


class HashEmbeddingAdapter(EmbeddingAdapter):
    """Zero-dependency deterministic local embedding adapter for offline/test execution."""

    def __init__(
        self,
        dimension: int = 384,
        model_name: str = "difflore-hash-v1",
        *,
        query_prefix: str = "",
        document_prefix: str = "",
    ) -> None:
        self.dimension = dimension
        self.model_name = model_name
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.normalization = True
        self.revision = "deterministic-v1"

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class SentenceTransformersEmbeddingAdapter(EmbeddingAdapter):
    """Local Sentence Transformers adapter (requires optional `sentence-transformers` package)."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-en-v1.5",
        dimension: int = 384,
        *,
        query_prefix: str = "",
        document_prefix: str = "",
        normalize_embeddings: bool = True,
        revision: str = "unspecified",
    ) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.normalization = normalize_embeddings
        self.revision = revision
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise ServiceUnavailableError(
                    "sentence-transformers is not installed; install difflore[ml] "
                    "or use ollama/hash",
                    details={"embedding_provider": "sentence_transformers"},
                ) from exc
            kwargs: dict[str, Any] = {}
            rev = (self.revision or "").strip()
            if rev and rev != "unspecified":
                kwargs["revision"] = rev
            self._model = SentenceTransformer(self.model_name, **kwargs)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        raw = model.encode(texts, normalize_embeddings=self.normalization)
        vectors = [[float(x) for x in row] for row in raw]
        _validate_dimensions(vectors, self.dimension, provider="sentence_transformers")
        return vectors


class OllamaEmbeddingAdapter(EmbeddingAdapter):
    """Local Ollama HTTP embedding adapter."""

    def __init__(
        self,
        base_url: str,
        model_name: str = "nomic-embed-text",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
        *,
        query_prefix: str = "",
        document_prefix: str = "",
        revision: str = "unspecified",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.normalization = False
        self.revision = revision

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/api/embed",
                    json={"model": self.model_name, "input": texts},
                )
                resp.raise_for_status()
                data = resp.json()
                raw_embeddings = data.get("embeddings") or []
                for vec in raw_embeddings:
                    vectors.append([float(x) for x in vec])
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                "Ollama embedding endpoint unavailable",
                details={"base_url": self.base_url, "error": str(exc)},
            ) from exc
        if len(vectors) != len(texts):
            raise ServiceUnavailableError("Ollama returned unexpected embedding count")
        _validate_dimensions(vectors, self.dimension, provider="ollama")
        return vectors


class OpenAIEmbeddingAdapter(EmbeddingAdapter):
    """Optional hosted OpenAI-compatible embedding adapter."""

    def __init__(
        self,
        api_key: str,
        model_name: str = "text-embedding-3-small",
        dimension: int = 1536,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 30.0,
        *,
        query_prefix: str = "",
        document_prefix: str = "",
        revision: str = "unspecified",
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.dimension = dimension
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.query_prefix = query_prefix
        self.document_prefix = document_prefix
        self.normalization = True
        self.revision = revision

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model_name, "input": texts},
                )
                resp.raise_for_status()
                items = resp.json().get("data", [])
                vectors = [[float(x) for x in item["embedding"]] for item in items]
                _validate_dimensions(vectors, self.dimension, provider="openai")
                return vectors
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                "Hosted OpenAI embedding endpoint unavailable",
                details={"error": str(exc)},
            ) from exc


class CachedEmbeddingAdapter(EmbeddingAdapter):
    """Wraps an EmbeddingAdapter with Redis caching keyed by model + content SHA-256."""

    def __init__(
        self,
        inner: EmbeddingAdapter,
        cache: CacheStore | None,
        *,
        ttl_seconds: int = 86400,
    ) -> None:
        self.inner = inner
        self.cache = cache
        self.ttl_seconds = ttl_seconds
        self.model_name = inner.model_name
        self.dimension = inner.dimension
        self.query_prefix = getattr(inner, "query_prefix", "")
        self.document_prefix = getattr(inner, "document_prefix", "")
        self.normalization = getattr(inner, "normalization", True)
        self.revision = getattr(inner, "revision", "unspecified")

    def _cache_key(self, text: str, *, kind: str = "raw") -> str:
        if kind == "raw":
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            return f"emb:{self.model_name}:{self.dimension}:{digest}"
        prefix = self.query_prefix if kind == "query" else self.document_prefix
        digest = hashlib.sha256(f"{prefix}\0{text}".encode()).hexdigest()
        return f"emb:{kind}:{self.model_name}:{self.dimension}:{digest}"

    def _embed_with_cache(
        self,
        texts: list[str],
        *,
        kind: str,
        compute_fn: Any,
    ) -> list[list[float]]:
        if not texts:
            return []
        if self.cache is None or self.ttl_seconds <= 0:
            return list(compute_fn(texts))

        results: list[list[float] | None] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_texts: list[str] = []

        for idx, text in enumerate(texts):
            key = self._cache_key(text, kind=kind)
            try:
                cached = self.cache.get_json(key)
            except Exception:
                cached = None
            if isinstance(cached, list) and len(cached) == self.dimension:
                results[idx] = [float(x) for x in cached]
            else:
                missing_indices.append(idx)
                missing_texts.append(text)

        if missing_texts:
            computed = list(compute_fn(missing_texts))
            for idx, vec in zip(missing_indices, computed, strict=True):
                results[idx] = vec
                try:
                    self.cache.set_json(
                        self._cache_key(texts[idx], kind=kind),
                        vec,
                        ttl_seconds=self.ttl_seconds,
                    )
                except Exception:
                    logger.debug("Skipping embedding cache write on Redis error")

        return [vec for vec in results if vec is not None]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._embed_with_cache(texts, kind="raw", compute_fn=self.inner.embed_texts)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed_with_cache(texts, kind="doc", compute_fn=self.inner.embed_documents)

    def embed_query(self, text: str) -> list[float]:
        return self._embed_with_cache(
            [text],
            kind="query",
            compute_fn=lambda batch: [self.inner.embed_query(batch[0])],
        )[0]


_DEFAULT_DIMENSIONS: dict[str, int] = {
    "hash": 384,
    "sentence_transformers": 384,
    "ollama": 768,
    "openai": 1536,
}


def _validate_dimensions(vectors: list[list[float]], expected: int, *, provider: str) -> None:
    for vec in vectors:
        if len(vec) != expected:
            raise ValidationError(
                f"Embedding dimension mismatch for {provider}: expected {expected}, got {len(vec)}",
                details={"provider": provider, "expected": expected, "actual": len(vec)},
            )


def create_embedding_adapter(
    settings: Settings | None = None,
    *,
    cache: CacheStore | None = None,
) -> EmbeddingAdapter:
    """Instantiate configured EmbeddingAdapter with optional Redis caching."""
    cfg = settings or get_settings()
    provider = cfg.embedding_provider.strip().lower()
    dim = cfg.embedding_dimension or _DEFAULT_DIMENSIONS.get(provider, 384)

    inner: EmbeddingAdapter
    if provider == "sentence_transformers":
        inner = SentenceTransformersEmbeddingAdapter(
            model_name=cfg.embedding_model,
            dimension=dim,
        )
    elif provider == "ollama":
        inner = OllamaEmbeddingAdapter(
            base_url=cfg.ollama_base_url,
            model_name=cfg.embedding_model,
            dimension=dim,
        )
    elif provider == "openai":
        if cfg.openai_api_key is None:
            raise ValidationError("OPENAI_API_KEY is required when embedding_provider='openai'")
        inner = OpenAIEmbeddingAdapter(
            api_key=cfg.openai_api_key.get_secret_value(),
            model_name=cfg.embedding_model,
            dimension=dim,
        )
    elif provider == "hash":
        inner = HashEmbeddingAdapter(dimension=dim)
    else:
        raise ValidationError(
            f"Unsupported embedding_provider: {cfg.embedding_provider}",
            details={"embedding_provider": cfg.embedding_provider},
        )

    if cache is not None and cfg.embedding_cache_ttl_seconds > 0:
        return CachedEmbeddingAdapter(inner, cache, ttl_seconds=cfg.embedding_cache_ttl_seconds)
    return inner
