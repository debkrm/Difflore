"""FastAPI application factory for Difflore."""

from __future__ import annotations

from fastapi import FastAPI

from difflore.api.deps import get_app_settings
from difflore.api.middleware import RequestIDMiddleware
from difflore.api.routes.health import router as health_router
from difflore.api.routes.v1.router import v1_router
from difflore.core.config import Settings, get_settings
from difflore.core.errors import register_exception_handlers
from difflore.core.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the Difflore FastAPI application."""
    active_settings = settings or get_settings()
    configure_logging(active_settings.difflore_log_level)

    application = FastAPI(
        title="Difflore API",
        version=active_settings.difflore_version,
        description="Repository-aware AI engineering assistant backend",
    )

    if settings is not None:
        application.dependency_overrides[get_app_settings] = lambda: settings

    application.add_middleware(RequestIDMiddleware)
    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(v1_router)
    return application


app = create_app()
