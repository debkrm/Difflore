"""Unit tests for FastAPI health, readiness, request IDs, and error handlers."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from difflore.api.deps import get_artifact_storage, get_db_session, get_job_queue, get_redis
from difflore.api.main import create_app
from difflore.api.routes import health as health_routes
from difflore.core.config import Settings
from difflore.storage.local import LocalArtifactStorage
from tests.conftest import FakeRedis

pytestmark = pytest.mark.unit


def _build_test_client(
    settings: Settings,
    db_session_factory: sessionmaker[Session],
    fake_redis: FakeRedis,
    tmp_path: Path,
) -> TestClient:
    app = create_app(settings)

    def _override_db() -> Iterator[Session]:
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_artifact_storage] = lambda: LocalArtifactStorage(
        tmp_path / "artifacts"
    )
    return TestClient(app)


def test_health_and_request_id_propagation(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    client = _build_test_client(tmp_settings, db_session_factory, FakeRedis(), tmp_path)

    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.headers.get("X-Request-ID")

    custom = client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert custom.status_code == 200
    assert custom.headers["X-Request-ID"] == "trace-123"


def test_readiness_returns_200_when_all_dependencies_ok(
    monkeypatch: pytest.MonkeyPatch,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(health_routes, "check_qdrant_health", lambda url, timeout: True)
    client = _build_test_client(tmp_settings, db_session_factory, FakeRedis(), tmp_path)

    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["database"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"
    assert body["dependencies"]["qdrant"]["status"] == "ok"
    assert body["dependencies"]["artifact_storage"]["status"] == "ok"


def test_readiness_returns_503_when_dependency_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(health_routes, "check_qdrant_health", lambda url, timeout: False)
    client = _build_test_client(tmp_settings, db_session_factory, FakeRedis(), tmp_path)

    resp = client.get("/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["qdrant"]["status"] == "unavailable"


def test_v1_info_and_rate_limit_error(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    limited_settings = Settings(
        **{
            **tmp_settings.model_dump(),
            "rate_limit_requests_per_minute": 1,
        }
    )
    client = _build_test_client(limited_settings, db_session_factory, FakeRedis(), tmp_path)

    first = client.get("/api/v1/info")
    assert first.status_code == 200
    assert first.json()["api_version"] == "v1"

    second = client.get("/api/v1/info")
    assert second.status_code == 429
    err = second.json()
    assert err["error"]["code"] == "rate_limit_exceeded"
    assert err["request_id"]


def test_validation_error_returns_structured_envelope(
    tmp_settings: Settings,
    db_session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    app = create_app(tmp_settings)

    def _override_db() -> Iterator[Session]:
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: FakeRedis()
    app.dependency_overrides[get_job_queue] = lambda: SimpleNamespace()
    client = TestClient(app)

    resp = client.post(
        "/api/v1/jobs",
        json={"job_type": "unsupported_type"},
        headers={"X-Request-ID": "val-err-1"},
    )
    assert resp.status_code == 422
    payload = resp.json()
    assert payload["error"]["code"] == "request_validation_error"
    assert payload["request_id"] == "val-err-1"
