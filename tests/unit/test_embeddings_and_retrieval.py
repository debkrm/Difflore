"""Unit tests for embedding adapters, Redis caching, Qdrant store, reranker, and context builder."""

from __future__ import annotations

import uuid
from pathlib import Path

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
from difflore.rag.qdrant_store import (
    ExperimentCollectionConfig,
    QdrantChunkStore,
    RetrievalFilters,
    RetrievedChunk,
)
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


def test_ollama_adapter_raises_on_dimension_mismatch() -> None:
    import httpx
    from langchain_core.embeddings import Embeddings

    from difflore.rag.embeddings import LangChainEmbeddingAdapter, OllamaEmbeddingAdapter

    def _mock_ollama_embed(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        return httpx.Response(
            200,
            json={"model": "nomic-embed-text", "embeddings": [[0.1, 0.2, 0.3]]},
        )

    adapter = OllamaEmbeddingAdapter(
        base_url="http://localhost:11434",
        dimension=768,
        client=httpx.Client(transport=httpx.MockTransport(_mock_ollama_embed)),
    )
    with pytest.raises(ValidationError, match="dimension mismatch"):
        adapter.embed_texts(["hello"])

    class _FakeEmbeddings(Embeddings):
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[float(idx + 1), 0.5, 0.5] for idx, _ in enumerate(texts)]

        def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.5, 0.5]

    lc_adapter = LangChainEmbeddingAdapter(
        provider="custom-lc",
        model_name="fake-lc-emb",
        dimension=3,
        query_prefix="Q: ",
        embeddings=_FakeEmbeddings(),
    )
    assert lc_adapter.embed_documents(["a", "b"]) == [[1.0, 0.5, 0.5], [2.0, 0.5, 0.5]]
    assert lc_adapter.embed_query("q") == [1.0, 0.5, 0.5]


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


def test_embed_documents_and_query_prefixes_with_cache() -> None:
    calls: list[list[str]] = []

    class _RecordingEmbedder(HashEmbeddingAdapter):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            calls.append(list(texts))
            return super().embed_texts(texts)

    inner = _RecordingEmbedder(
        dimension=32,
        query_prefix="search_query: ",
        document_prefix="search_document: ",
    )
    cache = CacheStore(FakeRedis())
    cached = CachedEmbeddingAdapter(inner, cache, ttl_seconds=60)

    doc_vecs = cached.embed_documents(["alpha"])
    query_vec = cached.embed_query("alpha")
    assert len(calls) == 2
    assert calls[0] == ["search_document: alpha"]
    assert calls[1] == ["search_query: alpha"]
    assert doc_vecs[0] != query_vec

    # Cached hits should not invoke inner again and must stay distinct per role
    assert cached.embed_documents(["alpha"]) == doc_vecs
    assert cached.embed_query("alpha") == query_vec
    assert len(calls) == 2


def test_experiment_fingerprinted_collection_rejects_incompatible_metadata() -> None:
    cfg_a = ExperimentCollectionConfig(
        model_name="BAAI/bge-small-en-v1.5",
        revision="rev1",
        dimension=64,
        prefix_config={"query_prefix": "", "document_prefix": ""},
        corpus_snapshot="snap-1",
        chunking_config={"strategy": "tree_sitter"},
        parser_version="v1",
        normalization=True,
        distance_metric="cosine",
    )
    cfg_b = ExperimentCollectionConfig(
        model_name="BAAI/bge-small-en-v1.5",
        revision="rev1",
        dimension=64,
        prefix_config={"query_prefix": "Represent: ", "document_prefix": ""},
        corpus_snapshot="snap-1",
        chunking_config={"strategy": "tree_sitter"},
        parser_version="v1",
        normalization=True,
        distance_metric="cosine",
    )
    assert cfg_a.fingerprint() != cfg_b.fingerprint()
    assert cfg_a.collection_name("exp") != cfg_b.collection_name("exp")

    client = QdrantClient(":memory:")
    store_a = QdrantChunkStore(client, experiment_config=cfg_a)
    store_a.ensure_collection()
    assert store_a.get_collection_metadata() == cfg_a.to_dict()

    # Attempting to reuse the same collection name with incompatible config must fail
    store_conflict = QdrantChunkStore(
        client,
        collection_name=store_a.collection_name,
        embedding_dimension=64,
        collection_metadata=cfg_b.to_dict(),
    )
    with pytest.raises(ValidationError, match="metadata mismatch"):
        store_conflict.ensure_collection()

    # Dimension mismatch must also fail
    store_dim_conflict = QdrantChunkStore(
        client,
        collection_name=store_a.collection_name,
        embedding_dimension=128,
    )
    with pytest.raises(ValidationError, match="dimension mismatch"):
        store_dim_conflict.ensure_collection()


def test_persistent_qdrant_collection_metadata_survives_reopen(tmp_path: Path) -> None:
    qdrant_dir = tmp_path / "qdrant_persist"
    cfg_a = ExperimentCollectionConfig(
        model_name="BAAI/bge-small-en-v1.5",
        revision="rev1",
        dimension=64,
        prefix_config={"query_prefix": "", "document_prefix": ""},
        corpus_snapshot="snap-1",
        chunking_config={"strategy": "a"},
        parser_version="v1",
        normalization=True,
        distance_metric="cosine",
    )
    cfg_b = ExperimentCollectionConfig(
        model_name="BAAI/bge-small-en-v1.5",
        revision="rev1",
        dimension=64,
        prefix_config={"query_prefix": "", "document_prefix": ""},
        corpus_snapshot="snap-1",
        chunking_config={"strategy": "b"},
        parser_version="v1",
        normalization=True,
        distance_metric="cosine",
    )

    c1 = QdrantClient(path=str(qdrant_dir))
    store1 = QdrantChunkStore(c1, experiment_config=cfg_a)
    store1.ensure_collection()
    col_name = store1.collection_name
    c1.close()

    c2 = QdrantClient(path=str(qdrant_dir))
    try:
        store_same = QdrantChunkStore(c2, collection_name=col_name, experiment_config=cfg_a)
        store_same.ensure_collection()
        assert store_same.get_collection_metadata() == cfg_a.to_dict()

        store_diff = QdrantChunkStore(
            c2,
            collection_name=col_name,
            embedding_dimension=64,
            collection_metadata=cfg_b.to_dict(),
        )
        with pytest.raises(ValidationError, match="metadata mismatch"):
            store_diff.ensure_collection()

        # Pre-existing collection without metadata must also be rejected when metadata is expected
        raw_store = QdrantChunkStore(c2, collection_name="legacy_no_meta", embedding_dimension=64)
        raw_store.ensure_collection()
        guarded = QdrantChunkStore(c2, collection_name="legacy_no_meta", experiment_config=cfg_a)
        with pytest.raises(ValidationError, match="no persisted experiment metadata"):
            guarded.ensure_collection()
    finally:
        c2.close()


def test_qdrant_distance_metric_and_explicit_constructor_validation() -> None:
    with pytest.raises(ValidationError, match="Unsupported distance_metric"):
        ExperimentCollectionConfig(
            model_name="m",
            revision="r",
            dimension=64,
            prefix_config={},
            corpus_snapshot="s",
            chunking_config={},
            parser_version="v1",
            distance_metric="manhattan",
        )

    cfg_dot = ExperimentCollectionConfig(
        model_name="m",
        revision="r",
        dimension=64,
        prefix_config={},
        corpus_snapshot="s",
        chunking_config={},
        parser_version="v1",
        distance_metric="dot",
    )
    client = QdrantClient(":memory:")
    explicit_store = QdrantChunkStore(
        client,
        collection_name="difflore_chunks",
        experiment_config=cfg_dot,
    )
    assert explicit_store.collection_name == "difflore_chunks"
    explicit_store.ensure_collection()

    with pytest.raises(ValidationError, match="distance metric mismatch"):
        QdrantChunkStore(
            client,
            collection_name="difflore_chunks",
            embedding_dimension=64,
            distance_metric="cosine",
        ).ensure_collection()

    with pytest.raises(ValidationError, match="embedding_dimension conflicts"):
        QdrantChunkStore(client, embedding_dimension=128, experiment_config=cfg_dot)
