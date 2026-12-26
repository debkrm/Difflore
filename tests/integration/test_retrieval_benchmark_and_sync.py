"""Integration tests for Qdrant chunk sync, Redis retrieval caching, and M3 benchmark."""

from __future__ import annotations

from pathlib import Path

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from difflore.core.config import Settings
from difflore.core.redis_client import CacheStore
from difflore.db.base import Base
from difflore.db.models import Branch, CodeChunk, IndexedFile, Repository, User, Workspace
from difflore.rag.embeddings import HashEmbeddingAdapter
from difflore.rag.eval import build_repo_chunks_for_eval, evaluate_retrieval_modes
from difflore.rag.qdrant_store import QdrantChunkStore, RetrievalFilters
from difflore.rag.retrieval import RetrievalService
from tests.conftest import FakeRedis

pytestmark = pytest.mark.integration


def test_retrieval_service_caches_results_in_redis() -> None:
    cache = CacheStore(FakeRedis())
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(
        QdrantClient(":memory:"),
        collection_name="cache_test",
        embedding_dimension=64,
    )
    settings = Settings(retrieval_cache_ttl_seconds=120, embedding_cache_ttl_seconds=120)
    service = RetrievalService(store=store, embedder=embedder, cache=cache, settings=settings)

    first = service.search("execute_job", mode="hybrid", top_k=5)
    assert first.cached is False

    second = service.search("execute_job", mode="hybrid", top_k=5)
    assert second.cached is True


def test_retrieval_cache_invalidated_on_resync(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'sync.db'}", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    cache = CacheStore(FakeRedis())
    embedder = HashEmbeddingAdapter(dimension=64)
    store = QdrantChunkStore(
        QdrantClient(":memory:"),
        collection_name="invalidation_test",
        embedding_dimension=64,
    )
    settings = Settings(retrieval_cache_ttl_seconds=300, embedding_cache_ttl_seconds=300)
    service = RetrievalService(store=store, embedder=embedder, cache=cache, settings=settings)

    with SessionLocal() as session:
        user = User(external_id="u1", username="dev")
        session.add(user)
        session.flush()
        ws = Workspace(name="W", slug="w1", owner_user_id=user.id)
        session.add(ws)
        session.flush()
        repo = Repository(workspace_id=ws.id, owner="o", name="r", full_name="o/r")
        session.add(repo)
        session.flush()
        branch = Branch(repository_id=repo.id, name="main")
        session.add(branch)
        session.flush()
        ifile = IndexedFile(
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="c1",
            file_path="app.py",
            content_sha256="h1",
            language="python",
            size_bytes=20,
            line_count=2,
        )
        session.add(ifile)
        session.flush()
        chunk = CodeChunk(
            indexed_file_id=ifile.id,
            repository_id=repo.id,
            branch_id=branch.id,
            commit_sha="c1",
            file_path="app.py",
            chunk_index=0,
            symbol_name="greet",
            symbol_type="function",
            language="python",
            start_line=1,
            end_line=2,
            content="def greet(): return 'v1'",
            content_sha256="ch1",
        )
        session.add(chunk)
        session.commit()

        service.sync_repository_chunks(session, repo.id)
        filters = RetrievalFilters(repository_id=str(repo.id))
        res1 = service.search("greet", mode="hybrid", top_k=5, filters=filters)
        assert res1.cached is False
        assert "v1" in res1.results[0].content

        res1_cached = service.search("greet", mode="hybrid", top_k=5, filters=filters)
        assert res1_cached.cached is True

        chunk.content = "def greet(): return 'v2'"
        chunk.commit_sha = "c2"
        session.commit()
        service.sync_repository_chunks(session, repo.id)

        res2 = service.search("greet", mode="hybrid", top_k=5, filters=filters)
        assert res2.cached is False
        assert "v2" in res2.results[0].content


def test_m3_retrieval_benchmark_across_modes() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    dataset_path = repo_root / "evals" / "datasets" / "m03_retrieval_benchmark.json"

    corpus_paths = {c.file_path for c in build_repo_chunks_for_eval(repo_root)}
    assert "evals/datasets/m03_retrieval_benchmark.json" not in corpus_paths
    assert "docs/m03-retrieval-benchmark.md" not in corpus_paths
    assert not any(p.startswith((".agents/", "tests/", "evals/")) for p in corpus_paths)

    metrics = evaluate_retrieval_modes(repo_root, dataset_path, top_k=5)
    assert metrics["hybrid"].recall_at_k >= 0.75
    assert metrics["hybrid"].exact_symbol_hit_rate >= metrics["vector"].exact_symbol_hit_rate
    assert metrics["hybrid"].exact_symbol_hit_rate == 1.0
