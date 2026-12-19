"""Live-service integration test for PostgreSQL + Redis + RQ worker round-trip.

Requires TEST_DATABASE_URL and TEST_REDIS_URL environment variables pointing
to running PostgreSQL and Redis instances (for example via Docker Compose).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from redis import Redis
from rq import SimpleWorker
from sqlalchemy import select

from difflore.db.models import IndexingJob, JobStatus
from difflore.db.session import create_db_engine, get_session_factory
from difflore.worker.queue import JobQueueService

pytestmark = pytest.mark.integration


def test_live_postgres_and_rq_worker_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    db_url = os.environ.get("TEST_DATABASE_URL")
    redis_url = os.environ.get("TEST_REDIS_URL")
    if not db_url or not redis_url:
        pytest.skip("Set TEST_DATABASE_URL and TEST_REDIS_URL to run live-service RQ integration")

    root_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(root_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(root_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("ARTIFACT_STORAGE_PATH", str(artifacts_dir))

    from difflore.core.config import get_settings
    from difflore.db.session import get_engine

    get_settings.cache_clear()
    get_engine.cache_clear()

    engine = create_db_engine(db_url)
    session_factory = get_session_factory(engine)
    redis_client = Redis.from_url(redis_url, decode_responses=False)
    queue_name = f"difflore-live-test-{uuid.uuid4().hex[:8]}"

    try:
        service = JobQueueService(redis_client=redis_client, queue_name=queue_name)
        with session_factory() as session:
            job = service.submit_job(
                session,
                job_type="sample",
                payload={"message": "live-rq-roundtrip"},
            )
            job_id = job.id

            cancel_target = service.submit_job(
                session,
                job_type="sample",
                payload={"message": "cancel-before-worker"},
            )
            cancelled = service.cancel_job(session, cancel_target.id)
            assert cancelled.status == JobStatus.CANCELLED.value

        worker = SimpleWorker([queue_name], connection=redis_client)
        worker.work(burst=True)

        with session_factory() as session:
            processed = session.scalar(select(IndexingJob).where(IndexingJob.id == job_id))
            assert processed is not None
            assert processed.status == JobStatus.SUCCEEDED.value
            assert processed.result_json is not None
            assert processed.result_json["echo"] == "live-rq-roundtrip"
            assert processed.artifact_ref is not None
            assert (artifacts_dir / processed.artifact_ref).is_file()
    finally:
        redis_client.close()
        engine.dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()
