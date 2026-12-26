"""Unit tests for embedding adapters, Redis caching, Qdrant store, reranker, and context builder."""

from __future__ import annotations

import uuid

import pytest
from qdrant_client import QdrantClient

from difflore.core.config import Settings
from difflore.core.errors import ValidationError
from difflore.core.redis_client import CacheStore
from difflore.db.models import CodeChunk
from difflore.rag.embeddings import (
    CachedEmbeddingAdapter,
    HashEmbeddingAdapter,
    create_embedding_adapter,
)
from difflore.rag.qdrant_store import QdrantChunkStore, RetrievalFilters, RetrievedChunk
from difflore.rag.retrieval import (
    SimpleLexicalReranker,
    assemble_context,
    deduplicate_overlapping_chunks,
)
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


def _make_chunk(
    *,
    repo_id: uuid.UUID,
    branch_id: uuid.UUID,
    file_path: str,
    symbol_name: str,
    symbol_type: str,
    language: str,
    start_line: int,
    end_line: int,
    content: str,
    idx: int = 0,
) -> CodeChunk:
    return CodeChunk(
        id=uuid.uuid4(),
        indexed_file_id=uuid.uuid4(),
        repository_id=repo_id,
        branch_id=branch_id,
        commit_sha="abc123def456",
        file_path=file_path,
        chunk_index=idx,
        symbol_name=symbol_name,
        symbol_type=symbol_type,
        language=language,
        start_line=start_line,
        end_line=end_line,
        content=content,
        content_sha256="deadbeef",
        imports_json=[],
        related_symbols_json=[],
        metadata_json={},
    )


def test_cached_embedding_adapter_hits_redis_cache() -> None:
    calls = 0

    class _CountingEmbedder(HashEmbeddingAdapter):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            nonlocal calls
            calls += 1
            return super().embed_texts(texts)

    cache = CacheStore(FakeRedis())
    cached = CachedEmbeddingAdapter(_CountingEmbedder(dimension=32), cache, ttl_seconds=60)

    v1 = cached.embed_texts(["def hello(): return 1", "def world(): return 2"])
    assert calls == 1
    v2 = cached.embed_texts(["def hello(): return 1"])
    assert calls == 1
    assert v2[0] == v1[0]


def test_create_embedding_adapter_validates_provider() -> None:
    default_adapter = create_embedding_adapter(Settings())
    assert default_adapter.dimension == 384
    assert len(default_adapter.embed_query("hello")) == 384

    ollama_adapter = create_embedding_adapter(Settings(embedding_provider="ollama"))
    assert ollama_adapter.dimension == 768

    openai_adapter = create_embedding_adapter(
        Settings(embedding_provider="openai", openai_api_key="sk-test")
    )
    assert openai_adapter.dimension == 1536

    adapter = create_embedding_adapter(Settings(embedding_provider="hash", embedding_dimension=64))
    assert adapter.dimension == 64

    with pytest.raises(ValidationError):
        create_embedding_adapter(Settings(embedding_provider="unknown_provider"))


def test_ollama_adapter_raises_on_dimension_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from difflore.rag.embeddings import OllamaEmbeddingAdapter

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"embeddings": [[0.1, 0.2, 0.3]]}

    class _FakeClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> _FakeClient:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, *args: object, **kwargs: object) -> _FakeResp:
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    adapter = OllamaEmbeddingAdapter(base_url="http://localhost:11434", dimension=768)
    with pytest.raises(ValidationError, match="dimension mismatch"):
        adapter.embed_texts(["hello"])


def test_qdrant_store_vector_lexical_hybrid_and_filters() -> None:
    repo_id = uuid.uuid4()
    branch_id = uuid.uuid4()
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(
        QdrantClient(":memory:"),
        collection_name="test_m3",
        embedding_dimension=64,
    )

    c1 = _make_chunk(
        repo_id=repo_id,
        branch_id=branch_id,
        file_path="src/auth/tokens.py",
        symbol_name="verify_jwt_signature",
        symbol_type="function",
        language="python",
        start_line=10,
        end_line=22,
        content=(
            "def verify_jwt_signature(token: str) -> bool:\n"
            "    raise ValueError('Invalid token signature')"
        ),
    )
    c2 = _make_chunk(
        repo_id=repo_id,
        branch_id=branch_id,
        file_path="docs/architecture.md",
        symbol_name="Authentication Flow",
        symbol_type="section",
        language="markdown",
        start_line=1,
        end_line=8,
        content=(
            "# Authentication Flow\nRequests are validated using JWT signatures before routing."
        ),
    )
    vectors = embedder.embed_texts([c1.content, c2.content])
    store.upsert_chunks(
        [c1, c2],
        vectors,
        repo_full_name="debkrm/Difflore",
        branch_names={str(branch_id): "main"},
    )

    q = "verify_jwt_signature"
    q_vec = embedder.embed_query(q)
    for mode in ("vector", "lexical", "hybrid"):
        hits = store.search(q, q_vec, mode=mode, top_k=5)
        assert hits
        assert hits[0].symbol_name == "verify_jwt_signature"

    filtered = store.search(
        "JWT",
        embedder.embed_query("JWT"),
        mode="hybrid",
        filters=RetrievalFilters(repository_id=str(repo_id), language="markdown"),
    )
    assert len(filtered) == 1
    assert filtered[0].file_path == "docs/architecture.md"

    # Boundary-aware path prefix & symbol filters
    c3 = _make_chunk(
        repo_id=repo_id,
        branch_id=branch_id,
        file_path="src/authority.py",
        symbol_name="check_authority",
        symbol_type="function",
        language="python",
        start_line=1,
        end_line=4,
        content="def check_authority():\n    return verify_jwt_signature('x')",
    )
    store.upsert_chunks(
        [c3],
        embedder.embed_texts([c3.content]),
        repo_full_name="debkrm/Difflore",
        branch_names={str(branch_id): "main"},
    )
    prefix_hits = store.search(
        "verify_jwt_signature",
        embedder.embed_query("verify_jwt_signature"),
        mode="hybrid",
        filters=RetrievalFilters(repository_id=str(repo_id), file_path_prefix="src/auth"),
    )
    assert [h.file_path for h in prefix_hits] == ["src/auth/tokens.py"]

    sym_hits = store.search(
        "authority",
        embedder.embed_query("authority"),
        mode="hybrid",
        filters=RetrievalFilters(repository_id=str(repo_id), symbol_name="check_authority"),
    )
    assert [h.symbol_name for h in sym_hits] == ["check_authority"]

    # Prefix-matching chunk ranked beyond initial top_k * 4 fetch window is still found
    noise_chunks = [
        _make_chunk(
            repo_id=repo_id,
            branch_id=branch_id,
            file_path=f"src/other/noise_{i}.py",
            symbol_name=f"noise_{i}",
            symbol_type="function",
            language="python",
            start_line=1,
            end_line=2,
            content="def noise():\n    return 'verify_jwt_signature'",
        )
        for i in range(12)
    ]
    store.upsert_chunks(
        noise_chunks,
        embedder.embed_texts([c.content for c in noise_chunks]),
        repo_full_name="debkrm/Difflore",
        branch_names={str(branch_id): "main"},
    )
    expanded_hits = store.search(
        "verify_jwt_signature",
        embedder.embed_query("verify_jwt_signature"),
        mode="hybrid",
        top_k=1,
        filters=RetrievalFilters(repository_id=str(repo_id), file_path_prefix="src/auth"),
    )
    assert [h.file_path for h in expanded_hits] == ["src/auth/tokens.py"]


def test_deduplicate_rerank_and_assemble_context_budget() -> None:
    chunks = [
        RetrievedChunk(
            chunk_id="1",
            repository_id="r1",
            repo_full_name="debkrm/Difflore",
            branch_id="b1",
            branch_name="main",
            commit_sha="abcdef123456",
            file_path="src/app.py",
            symbol_name="App",
            symbol_type="class",
            language="python",
            start_line=1,
            end_line=30,
            content="class App:\n    def run(self): pass",
            score=0.8,
            source_mode="hybrid",
        ),
        RetrievedChunk(
            chunk_id="2",
            repository_id="r1",
            repo_full_name="debkrm/Difflore",
            branch_id="b1",
            branch_name="main",
            commit_sha="abcdef123456",
            file_path="src/app.py",
            symbol_name="App.run",
            symbol_type="method",
            language="python",
            start_line=5,
            end_line=10,
            content="def run(self): pass",
            score=0.95,
            source_mode="hybrid",
        ),
        RetrievedChunk(
            chunk_id="3",
            repository_id="r1",
            repo_full_name="debkrm/Difflore",
            branch_id="b1",
            branch_name="main",
            commit_sha="abcdef123456",
            file_path="README.md",
            symbol_name="Overview",
            symbol_type="section",
            language="markdown",
            start_line=1,
            end_line=5,
            content="x" * 2000,
            score=0.4,
            source_mode="hybrid",
        ),
    ]

    reranked = SimpleLexicalReranker().rerank("App.run", chunks)
    assert reranked[0].chunk_id == "2"

    deduped = deduplicate_overlapping_chunks(reranked)
    assert [c.chunk_id for c in deduped] == ["2", "3"]

    assembled = assemble_context(deduped, char_budget=500)
    assert len(assembled.citations) == 1
    assert assembled.dropped_chunks == 1
    assert (
        "[debkrm/Difflore@abcdef123456] src/app.py:5-10 (App.run, method)" in assembled.context_text
    )
