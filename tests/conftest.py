"""Shared test fixtures and in-memory fakes for unit, integration, and e2e tests."""

from __future__ import annotations

import fnmatch
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from difflore.core.config import Settings
from difflore.db.base import Base
from difflore.db.session import create_db_engine, get_session_factory


class FakeRedis:
    """Minimal synchronous Redis double for unit tests (cache, locks, rate limits, RQ stubbing)."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[bytes, float | None]] = {}
        self._hashes: dict[str, dict[bytes, bytes]] = {}
        self._lists: dict[str, list[bytes]] = {}
        self._sets: dict[str, set[bytes]] = {}
        self._zsets: dict[str, dict[bytes, float]] = {}

    def _prune(self, key: str) -> None:
        item = self._store.get(key)
        if item is not None and item[1] is not None and time.monotonic() >= item[1]:
            del self._store[key]

    @staticmethod
    def _to_bytes(val: str | bytes | int | float) -> bytes:
        if isinstance(val, bytes):
            return val
        return str(val).encode("utf-8")

    def ping(self) -> bool:
        return True

    def close(self) -> None:
        return None

    def get(self, key: str | bytes) -> bytes | None:
        k = key.decode("utf-8") if isinstance(key, bytes) else key
        self._prune(k)
        item = self._store.get(k)
        return item[0] if item is not None else None

    def set(
        self,
        key: str | bytes,
        value: str | bytes | int | float,
        *,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
    ) -> bool:
        k = key.decode("utf-8") if isinstance(key, bytes) else key
        self._prune(k)
        if nx and k in self._store:
            return False
        expires_at: float | None = None
        if px is not None:
            expires_at = time.monotonic() + (px / 1000.0)
        elif ex is not None:
            expires_at = time.monotonic() + ex
        self._store[k] = (self._to_bytes(value), expires_at)
        return True

    def delete(self, *keys: str | bytes) -> int:
        deleted = 0
        for key in keys:
            k = key.decode("utf-8") if isinstance(key, bytes) else key
            if k in self._store:
                del self._store[k]
                deleted += 1
        return deleted

    def keys(self, pattern: str = "*") -> list[bytes]:
        return [k.encode("utf-8") for k in self._store if fnmatch.fnmatch(k, pattern)]

    def eval(self, script: str, numkeys: int, *args: Any) -> Any:
        keys = [a.decode("utf-8") if isinstance(a, bytes) else str(a) for a in args[:numkeys]]
        argv = [a.decode("utf-8") if isinstance(a, bytes) else str(a) for a in args[numkeys:]]

        if 'redis.call("del", KEYS[1])' in script:
            key, token = keys[0], argv[0]
            current = self.get(key)
            if current is not None and current.decode("utf-8") == token:
                self.delete(key)
                return 1
            return 0

        if 'redis.call("incr", KEYS[1])' in script:
            key = keys[0]
            window = int(argv[0])
            self._prune(key)
            existing = self._store.get(key)
            if existing is None:
                count = 1
                expires_at = time.monotonic() + window
            else:
                count = int(existing[0].decode("utf-8")) + 1
                expires_at = existing[1]
            self._store[key] = (str(count).encode("utf-8"), expires_at)
            ttl = max(0, int(expires_at - time.monotonic())) if expires_at else window
            return [count, ttl]

        raise NotImplementedError("Unsupported Lua script in FakeRedis")


@pytest.fixture()
def tmp_settings(tmp_path: Path) -> Settings:
    """Create isolated Settings pointing to a temporary SQLite DB and artifact folder."""
    db_file = tmp_path / "test.db"
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        difflore_env="test",
        difflore_log_level="WARNING",
        database_url=f"sqlite+pysqlite:///{db_file.as_posix()}",
        redis_url="redis://localhost:6379/15",
        qdrant_url="http://localhost:6333",
        artifact_storage_path=artifacts_dir,
        rate_limit_requests_per_minute=100,
    )


@pytest.fixture()
def sqlite_engine(tmp_settings: Settings) -> Engine:
    """Create a fresh SQLite engine with all ORM tables created."""
    engine = create_db_engine(tmp_settings.database_url)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session_factory(sqlite_engine: Engine) -> sessionmaker[Session]:
    """Return a sessionmaker bound to the fresh SQLite test engine."""
    return get_session_factory(sqlite_engine)


@pytest.fixture()
def db_session(db_session_factory: sessionmaker[Session]) -> Session:
    """Provide a SQLAlchemy session for a single test."""
    with db_session_factory() as session:
        yield session
