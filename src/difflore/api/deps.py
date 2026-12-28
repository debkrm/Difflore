"""FastAPI dependency providers."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends
from qdrant_client import QdrantClient
from redis import Redis
from sqlalchemy.orm import Session

from difflore.agent.ask_service import AskService
from difflore.agent.llm import LLMAdapter, create_llm_adapter
from difflore.core.config import Settings, get_settings
from difflore.core.redis_client import CacheStore, get_redis_client
from difflore.db.session import get_db
from difflore.docs.service import DocsService
from difflore.fix.service import FixService
from difflore.mcp.server import DiffloreMcpServer
from difflore.pr.github import GitHubClient
from difflore.pr.service import PrService
from difflore.rag.embeddings import create_embedding_adapter
from difflore.rag.qdrant_store import QdrantChunkStore
from difflore.rag.retrieval import RetrievalService
from difflore.storage.base import ArtifactStorage
from difflore.storage.local import LocalArtifactStorage
from difflore.worker.queue import JobQueueService


def get_app_settings() -> Settings:
    """Provide application settings."""
    return get_settings()


def get_db_session(db: Session = Depends(get_db)) -> Iterator[Session]:
    """Yield a SQLAlchemy database session."""
    yield db


def get_redis(settings: Settings = Depends(get_app_settings)) -> Iterator[Redis]:
    """Yield a Redis client closed after request completion."""
    client = get_redis_client(settings.redis_url, decode_responses=False)
    try:
        yield client
    finally:
        client.close()


def get_artifact_storage(settings: Settings = Depends(get_app_settings)) -> ArtifactStorage:
    """Provide configured artifact storage adapter."""
    return LocalArtifactStorage(settings.artifact_storage_path)


def get_job_queue(
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> JobQueueService:
    """Provide RQ-backed job coordination service."""
    return JobQueueService(redis_client=redis_client, queue_name=settings.rq_queue_name)


def get_qdrant_client(settings: Settings = Depends(get_app_settings)) -> Iterator[QdrantClient]:
    """Yield a Qdrant client closed after request completion."""
    client = QdrantClient(
        url=settings.qdrant_url, timeout=settings.difflore_readiness_timeout_seconds
    )
    try:
        yield client
    finally:
        client.close()


def get_retrieval_service(
    qdrant_client: QdrantClient = Depends(get_qdrant_client),
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> RetrievalService:
    """Provide hybrid Qdrant retrieval service with Redis caching."""
    cache = CacheStore(redis_client)
    embedder = create_embedding_adapter(settings, cache=cache)
    store = QdrantChunkStore(
        qdrant_client,
        collection_name=settings.qdrant_collection_name,
        embedding_dimension=embedder.dimension,
    )
    return RetrievalService(store=store, embedder=embedder, cache=cache, settings=settings)


def get_llm_adapter(settings: Settings = Depends(get_app_settings)) -> LLMAdapter:
    """Provide configured LLM adapter."""
    return create_llm_adapter(settings)


def get_ask_service(
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    llm: LLMAdapter = Depends(get_llm_adapter),
    settings: Settings = Depends(get_app_settings),
) -> AskService:
    """Provide read-only /ask agent service."""
    return AskService(retrieval_service=retrieval_service, llm=llm, settings=settings)


def get_fix_service(
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    llm: LLMAdapter = Depends(get_llm_adapter),
    storage: ArtifactStorage = Depends(get_artifact_storage),
    settings: Settings = Depends(get_app_settings),
) -> FixService:
    """Provide proposal-only /fix diagnosis service."""
    return FixService(
        retrieval_service=retrieval_service,
        llm=llm,
        storage=storage,
        settings=settings,
    )


def get_github_client(settings: Settings = Depends(get_app_settings)) -> GitHubClient:
    """Provide GitHub REST API client."""
    token = settings.github_token.get_secret_value() if settings.github_token else None
    return GitHubClient(token=token, api_base_url=settings.github_api_base_url)


def get_pr_service(
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    llm: LLMAdapter = Depends(get_llm_adapter),
    storage: ArtifactStorage = Depends(get_artifact_storage),
    github_client: GitHubClient = Depends(get_github_client),
    settings: Settings = Depends(get_app_settings),
) -> PrService:
    """Provide approval-gated /pr code change and pull request service."""
    return PrService(
        retrieval_service=retrieval_service,
        llm=llm,
        storage=storage,
        github_client=github_client,
        settings=settings,
    )


def get_docs_service(
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    llm: LLMAdapter = Depends(get_llm_adapter),
    storage: ArtifactStorage = Depends(get_artifact_storage),
    settings: Settings = Depends(get_app_settings),
) -> DocsService:
    """Provide grounded /docs documentation proposal service."""
    return DocsService(
        retrieval_service=retrieval_service,
        llm=llm,
        storage=storage,
        settings=settings,
    )


def get_mcp_server(
    db: Session = Depends(get_db_session),
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    settings: Settings = Depends(get_app_settings),
) -> DiffloreMcpServer:
    """Provide workspace-scoped Difflore MCP server."""
    return DiffloreMcpServer(
        settings=settings,
        db=db,
        retrieval_service=retrieval_service,
    )
