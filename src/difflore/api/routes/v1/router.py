"""Version 1 API router aggregation."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from difflore.api.deps import get_app_settings
from difflore.api.middleware import enforce_rate_limit
from difflore.api.routes.v1 import (
    ask,
    docs,
    fix,
    governance,
    jobs,
    mcp,
    pr,
    repositories,
    retrieval,
    workspaces,
)
from difflore.api.schemas import ApiInfoResponse
from difflore.core.config import Settings

v1_router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(enforce_rate_limit)],
)


@v1_router.get("/info", response_model=ApiInfoResponse, tags=["system"])
def api_info(settings: Settings = Depends(get_app_settings)) -> ApiInfoResponse:
    """Return API version and runtime adapter configuration summary."""
    return ApiInfoResponse(
        version=settings.difflore_version,
        environment=settings.difflore_env,
        llm_provider=settings.llm_provider,
        embedding_provider=settings.embedding_provider,
    )


v1_router.include_router(jobs.router)
v1_router.include_router(repositories.router)
v1_router.include_router(retrieval.router)
v1_router.include_router(ask.router)
v1_router.include_router(fix.router)
v1_router.include_router(pr.router)
v1_router.include_router(docs.router)
v1_router.include_router(mcp.router)
v1_router.include_router(workspaces.router)
v1_router.include_router(governance.router)
