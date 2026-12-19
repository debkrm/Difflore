"""Database engine and session management."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from difflore.core.config import get_settings


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured database URL."""
    url = database_url or get_settings().database_url
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Return cached default SQLAlchemy engine."""
    return create_db_engine()


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Build a SQLAlchemy session factory bound to an engine."""
    target_engine = engine or get_engine()
    return sessionmaker(
        bind=target_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a database session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_health(engine: Engine | None = None) -> bool:
    """Verify database connectivity with a lightweight SELECT 1 probe."""
    target_engine = engine or get_engine()
    with target_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
