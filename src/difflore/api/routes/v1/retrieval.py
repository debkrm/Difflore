"""Version 1 hybrid retrieval and embedding sync endpoints."""

from __future__ import annotations

import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from difflore.api.deps import get_db_session, get_retrieval_service
from difflore.api.schemas import (
    ChunkCitationResponse,
    EmbeddingSyncResponse,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievedChunkResponse,
)
from difflore.rag.qdrant_store import RetrievalFilters
from difflore.rag.retrieval import RetrievalService

router = APIRouter(tags=["retrieval"])


@router.post("/retrieval/search", response_model=RetrievalSearchResponse)
def search_chunks(
    request: RetrievalSearchRequest,
    retrieval: RetrievalService = Depends(get_retrieval_service),
) -> RetrievalSearchResponse:
    """Search indexed chunks using vector, lexical (BM25), or hybrid RRF mode."""
    filters = RetrievalFilters(
        repository_id=str(request.repository_id) if request.repository_id else None,
        branch_id=str(request.branch_id) if request.branch_id else None,
        branch_name=request.branch_name,
        language=request.language,
        file_path_prefix=request.file_path_prefix,
        symbol_name=request.symbol_name,
        symbol_type=request.symbol_type,
    )
    res = retrieval.search(
        request.query,
        mode=request.mode,
        top_k=request.top_k,
        rerank=request.rerank,
        char_budget=request.char_budget,
        filters=filters,
    )
    return RetrievalSearchResponse(
        query=res.query,
        mode=res.mode,
        cached=res.cached,
        context_text=res.assembled.context_text,
        total_chars=res.assembled.total_chars,
        dropped_chunks=res.assembled.dropped_chunks,
        citations=[ChunkCitationResponse(**asdict(c)) for c in res.assembled.citations],
        results=[RetrievedChunkResponse(**asdict(r)) for r in res.results],
    )


@router.post(
    "/repositories/{repository_id}/embeddings/sync",
    response_model=EmbeddingSyncResponse,
)
def sync_repository_embeddings(
    repository_id: uuid.UUID,
    branch_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db_session),
    retrieval: RetrievalService = Depends(get_retrieval_service),
) -> EmbeddingSyncResponse:
    """Embed and upsert repository CodeChunk rows into Qdrant."""
    synced = retrieval.sync_repository_chunks(db, repository_id, branch_id=branch_id)
    return EmbeddingSyncResponse(
        repository_id=repository_id,
        branch_id=branch_id,
        synced_chunks=synced,
    )
