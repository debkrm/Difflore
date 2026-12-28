"""Unit and API tests for Milestone 9 production hardening features."""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from difflore.api.deps import (
    get_app_settings,
    get_artifact_storage,
    get_db_session,
    get_job_queue,
    get_redis,
)
from difflore.api.main import create_app
from difflore.core.auth import create_access_token, verify_access_token
from difflore.core.config import Settings
from difflore.core.cost import estimate_indexing_cost_usd, estimate_llm_cost_usd, record_usage
from difflore.core.errors import AuthenticationError
from difflore.core.observability import record_audit_event
from difflore.db.base import Base, utc_now
from difflore.db.models import (
    ActionClass,
    Conversation,
    IndexingJob,
    JobStatus,
    Repository,
)
from difflore.storage.local import LocalArtifactStorage
from difflore.worker.queue import JobQueueService
from difflore.worker.tasks import execute_job


class _FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, bytes] = {}
        self.lists: dict[str, list[bytes]] = {}
        self.counters: dict[str, int] = {}

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> bytes | None:
        return self.kv.get(key)

    def set(
        self,
        key: str,
        value: str | bytes,
        nx: bool = False,
        px: int | None = None,
        ex: int | None = None,
    ) -> bool:
        if nx and key in self.kv:
            return False
        self.kv[key] = value.encode() if isinstance(value, str) else value
        return True

    def eval(self, script: str, numkeys: int, *args: str) -> Any:
        key = args[0]
        if "incr" in script:
            self.counters[key] = self.counters.get(key, 0) + 1
            return [self.counters[key], int(args[1])]
        if "del" in script:
            if self.kv.get(key) == (args[1].encode() if isinstance(args[1], str) else args[1]):
                del self.kv[key]
                return 1
            return 0
        return 0

    def rpush(self, key: str, value: str | bytes) -> int:
        raw = value.encode() if isinstance(value, str) else value
        self.lists.setdefault(key, []).append(raw)
        return len(self.lists[key])

    def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    def hincrbyfloat(self, name: str, key: str, amount: float = 1.0) -> float:
        bucket = self.kv.setdefault(f"hash:{name}", {})  # type: ignore[assignment]
        cur = float(bucket.get(key, 0.0)) + amount  # type: ignore[union-attr]
        bucket[key] = str(cur)  # type: ignore[index]
        return cur

    def hgetall(self, name: str) -> dict[bytes, bytes]:
        bucket = self.kv.get(f"hash:{name}", {})
        if not isinstance(bucket, dict):
            return {}
        return {str(k).encode(): str(v).encode() for k, v in bucket.items()}

    def close(self) -> None:
        return None


def _make_test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.mark.unit
def test_settings_loads_docker_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "auth_secret_key").write_text("super-secret-from-file\n", encoding="utf-8")
    (secrets_dir / "auth_bootstrap_secret").write_text("bootstrap-from-file\n", encoding="utf-8")

    token_file = tmp_path / "gh_token"
    token_file.write_text("ghp_file_secret_value_1234567890", encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN_FILE", str(token_file))
    # Placeholders in env must be overridden by secret files
    monkeypatch.setenv("AUTH_SECRET_KEY", "replace-with-32-byte-random-secret")
    monkeypatch.setenv("AUTH_BOOTSTRAP_SECRET", "replace-with-bootstrap-secret")

    settings = Settings(secrets_dir=secrets_dir, auth_enabled=True, _env_file=None)
    assert settings.auth_secret_key.get_secret_value() == "super-secret-from-file"
    assert settings.auth_bootstrap_secret is not None
    assert settings.auth_bootstrap_secret.get_secret_value() == "bootstrap-from-file"
    assert settings.github_token is not None
    assert settings.github_token.get_secret_value() == "ghp_file_secret_value_1234567890"

    # Startup guard rejects placeholder/default auth_secret_key when auth_enabled=True
    with pytest.raises(ValueError):
        Settings(
            secrets_dir=tmp_path / "empty_secrets",
            auth_enabled=True,
            auth_secret_key="replace-with-32-byte-random-secret",
            auth_bootstrap_secret="strong-bootstrap-secret",
            _env_file=None,
        )

    # Startup guard rejects placeholder auth_bootstrap_secret when auth_enabled=True
    with pytest.raises(ValueError):
        Settings(
            secrets_dir=tmp_path / "empty_secrets",
            auth_enabled=True,
            auth_secret_key="strong-auth-secret-key",
            auth_bootstrap_secret="replace-with-bootstrap-secret",
            _env_file=None,
        )

    # Startup guard rejects auth_enabled=False in production
    with pytest.raises(ValueError):
        Settings(
            secrets_dir=tmp_path / "empty_secrets",
            difflore_env="production",
            auth_enabled=False,
            _env_file=None,
        )


@pytest.mark.unit
def test_bearer_token_roundtrip_and_tamper_rejection() -> None:
    uid = uuid.uuid4()
    token = create_access_token(
        user_id=uid,
        external_id="discord:123",
        username="alice",
        secret_key="test-secret-key",
        ttl_seconds=300,
    )
    principal = verify_access_token(token, secret_key="test-secret-key")
    assert principal.user_id == uid
    assert principal.username == "alice"

    with pytest.raises(AuthenticationError):
        verify_access_token(token + "tampered", secret_key="test-secret-key")

    expired = create_access_token(
        user_id=uid,
        external_id="discord:123",
        username="alice",
        secret_key="test-secret-key",
        ttl_seconds=-10,
    )
    with pytest.raises(AuthenticationError):
        verify_access_token(expired, secret_key="test-secret-key")


@pytest.mark.unit
def test_cost_estimation_free_build_and_hosted() -> None:
    assert estimate_llm_cost_usd("ollama", "llama3.1:8b", 10000, 2000) == 0.0
    assert estimate_indexing_cost_usd("hash", 500) == 0.0
    hosted = estimate_llm_cost_usd("openai", "gpt-4o-mini", 1_000_000, 1_000_000)
    assert hosted == pytest.approx(0.75)


@pytest.mark.unit
def test_job_dead_letter_and_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    SessionLocal = _make_test_db()
    fake_redis = _FakeRedis()
    storage = LocalArtifactStorage(tmp_path / "artifacts")

    with SessionLocal() as db:
        job = IndexingJob(
            job_type="sample",
            status=JobStatus.QUEUED.value,
            max_retries=2,
            payload_json={"simulate_failure": True, "fail_until_attempt": 5},
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    # Attempt 1 -> FAILED with next_retry_at
    with pytest.raises(RuntimeError):
        execute_job(
            str(job_id),
            session_factory=SessionLocal,
            redis_client=fake_redis,  # type: ignore[arg-type]
            storage=storage,
        )
    with SessionLocal() as db:
        j1 = db.get(IndexingJob, job_id)
        assert j1 is not None
        assert j1.status == JobStatus.FAILED.value
        assert j1.next_retry_at is not None

    # Attempt 2 -> DEAD_LETTERED and pushed to Redis DLQ
    with pytest.raises(RuntimeError):
        execute_job(
            str(job_id),
            session_factory=SessionLocal,
            redis_client=fake_redis,  # type: ignore[arg-type]
            storage=storage,
        )
    with SessionLocal() as db:
        j2 = db.get(IndexingJob, job_id)
        assert j2 is not None
        assert j2.status == JobStatus.DEAD_LETTERED.value
        assert j2.dead_lettered_at is not None
        assert fake_redis.llen("difflore:dlq:difflore-default") == 1

        # Replay resets attempts and re-enqueues
        queue_svc = JobQueueService(fake_redis)  # type: ignore[arg-type]
        monkeypatch.setattr(
            queue_svc.queue,
            "enqueue",
            lambda *a, **kw: type("RQ", (), {"id": "rq-replay-1"})(),
        )
        replayed = queue_svc.replay_dlq_job(db, job_id)
        assert replayed.status == JobStatus.QUEUED.value
        assert replayed.attempts == 0
        assert replayed.dead_lettered_at is None


@pytest.mark.unit
def test_workspace_usage_audit_export_retention_and_metrics(tmp_path: Path) -> None:
    SessionLocal = _make_test_db()
    fake_redis = _FakeRedis()
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    settings = Settings(
        auth_enabled=True,
        auth_secret_key="m09-test-secret-key",
        auth_bootstrap_secret="m09-bootstrap-secret",
        worker_dlq_alert_threshold=1,
        rate_limit_user_requests_per_minute=50,
        _env_file=None,
    )

    app = create_app(settings)

    def _override_db():
        with SessionLocal() as s:
            yield s

    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_artifact_storage] = lambda: storage
    app.dependency_overrides[get_job_queue] = lambda: JobQueueService(fake_redis)  # type: ignore[arg-type]

    client = TestClient(app)

    # Unauthenticated /workspaces and /auth/tokens rejected when auth_enabled=True
    assert client.get("/api/v1/workspaces").status_code == 401
    assert (
        client.post(
            "/api/v1/auth/tokens",
            json={"external_id": "discord:alice", "username": "alice"},
        ).status_code
        == 401
    )

    # Issue token for Alice with valid bootstrap secret
    tok_resp = client.post(
        "/api/v1/auth/tokens",
        json={"external_id": "discord:alice", "username": "alice"},
        headers={"X-Auth-Bootstrap-Secret": "m09-bootstrap-secret"},
    )
    assert tok_resp.status_code == 200
    alice_token = tok_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {alice_token}"}

    # Create workspace
    ws_resp = client.post(
        "/api/v1/workspaces",
        json={"name": "Alpha Team", "slug": "alpha-team"},
        headers=headers,
    )
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    # Register and disconnect repository
    repo_resp = client.post(
        "/api/v1/repositories",
        json={"workspace_id": ws_id, "owner": "acme", "name": "core"},
        headers=headers,
    )
    assert repo_resp.status_code == 201
    repo_id = repo_resp.json()["id"]

    # Record usage and audit event
    with SessionLocal() as db:
        record_usage(
            db,
            task_type="ask",
            provider="openai",
            model="gpt-4o-mini",
            prompt_tokens=1000,
            completion_tokens=500,
            tool_calls_count=2,
            latency_ms=120,
            workspace_id=uuid.UUID(ws_id),
            user_id=uuid.UUID(tok_resp.json()["user_id"]),
            repository_id=uuid.UUID(repo_id),
            commit_sha="abc1234",
        )
        record_audit_event(
            db,
            tool_name="read_file",
            action_class=ActionClass.READ_ONLY.value,
            target_summary="Read README.md",
            outcome="succeeded",
            workspace_id=uuid.UUID(ws_id),
            user_id=uuid.UUID(tok_resp.json()["user_id"]),
            repository_id=uuid.UUID(repo_id),
            commit_sha="abc1234",
        )
        # Add an old conversation for retention purge test
        old_convo = Conversation(
            workspace_id=uuid.UUID(ws_id),
            user_id=uuid.UUID(tok_resp.json()["user_id"]),
            title="Old thread",
            created_at=utc_now() - timedelta(days=120),
            updated_at=utc_now() - timedelta(days=120),
        )
        db.add(old_convo)
        db.commit()

    # Usage summary & audit query
    usage_res = client.get(f"/api/v1/usage/summary?workspace_id={ws_id}", headers=headers)
    assert usage_res.status_code == 200
    assert usage_res.json()["total_tokens"] == 1500
    assert usage_res.json()["estimated_cost_usd"] > 0

    audit_res = client.get(f"/api/v1/audit/events?workspace_id={ws_id}", headers=headers)
    assert audit_res.status_code == 200
    assert any(ev["commit_sha"] == "abc1234" for ev in audit_res.json())

    # Export workspace
    export_res = client.get(f"/api/v1/workspaces/{ws_id}/export", headers=headers)
    assert export_res.status_code == 200
    assert len(export_res.json()["repositories"]) == 1

    # Disconnect repository
    del_res = client.delete(f"/api/v1/repositories/{repo_id}", headers=headers)
    assert del_res.status_code == 204
    with SessionLocal() as db:
        assert db.get(Repository, uuid.UUID(repo_id)) is None

    # Retention dry-run & execute
    dry = client.post(
        f"/api/v1/governance/retention/run?workspace_id={ws_id}&dry_run=true",
        headers=headers,
    )
    assert dry.status_code == 200
    assert dry.json()["deleted"]["conversations"] == 1

    real_run = client.post(
        f"/api/v1/governance/retention/run?workspace_id={ws_id}&dry_run=false",
        headers=headers,
    )
    assert real_run.status_code == 200
    assert real_run.json()["deleted"]["conversations"] == 1

    # Prometheus metrics include worker-synced Redis counters & summaries + trace ID header
    from difflore.core.observability import MetricsRegistry, metrics_registry

    metrics_registry.sync_counter_to_redis(
        fake_redis,
        "difflore_jobs_total",
        labels={"job_type": "sample", "status": "succeeded"},
    )
    with SessionLocal() as db:
        record_usage(
            db,
            task_type="index",
            provider="hash",
            model="BAAI/bge-small-en-v1.5",
            indexing_chunks=12,
            prompt_tokens=240,
            latency_ms=45,
            workspace_id=uuid.UUID(ws_id),
            redis_client=fake_redis,
        )
    # Verify cross-process rendering via a fresh registry that has no local in-process state
    fresh_registry = MetricsRegistry()
    cross_process_prom = fresh_registry.render_prometheus(redis_client=fake_redis)
    assert "difflore_jobs_total" in cross_process_prom
    assert "difflore_llm_tokens_total" in cross_process_prom
    assert "difflore_task_latency_ms_sum" in cross_process_prom

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "difflore_http_requests_total" in metrics_res.text
    assert "X-Trace-ID" in metrics_res.headers

    # Alertable health check detects DLQ backlog
    fake_redis.rpush("difflore:dlq:difflore-default", b'{"job_id":"1"}')
    alerts_res = client.get("/health/alerts")
    # Note: Qdrant is not running in unit test, so critical or warning is returned
    assert alerts_res.json()["dlq_depth"] == 1


@pytest.mark.unit
def test_backup_restore_scripts_with_stubbed_binaries(tmp_path: Path) -> None:
    """Execute actual scripts/backup.sh and scripts/restore.sh with stubbed CLI binaries."""
    import os
    import subprocess

    repo_root = Path(__file__).resolve().parents[2]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    # Stub docker (report no running postgres container so direct pg_dump/pg_restore path runs)
    (bin_dir / "docker").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    (bin_dir / "pg_dump").write_text("#!/usr/bin/env bash\necho 'PGDMP_TEST'\n", encoding="utf-8")
    (bin_dir / "pg_restore").write_text("#!/usr/bin/env bash\ncat >/dev/null\n", encoding="utf-8")
    (bin_dir / "curl").write_text(
        "#!/usr/bin/env bash\n"
        "for arg in \"$@\"; do\n"
        "  if [[ \"$prev\" == \"-o\" ]]; then echo 'QDRANT_SNAP' > \"$arg\"; exit 0; fi\n"
        "  prev=\"$arg\"\n"
        "done\n"
        "echo '{\"result\":{\"name\":\"snap-1\"}}'\n",
        encoding="utf-8",
    )
    for tool in ("docker", "pg_dump", "pg_restore", "curl"):
        (bin_dir / tool).chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"

    backup_out = subprocess.run(
        ["bash", str(repo_root / "scripts" / "backup.sh"), "backups"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[backup] Completed:" in backup_out.stdout
    dirs = list((tmp_path / "backups").iterdir())
    assert len(dirs) == 1
    rel_backup = f"backups/{dirs[0].name}"

    restore_out = subprocess.run(
        ["bash", str(repo_root / "scripts" / "restore.sh"), rel_backup],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "postgres.dump: OK" in restore_out.stdout
    assert "[restore] Completed from" in restore_out.stdout


@pytest.mark.unit
def test_prod_compose_services_satisfy_settings_guard(tmp_path: Path) -> None:
    """Verify api, worker, and bot in docker-compose.prod.yml all enforce AUTH_ENABLED=true."""
    prod_text = Path("docker-compose.prod.yml").read_text(encoding="utf-8")
    assert prod_text.count('AUTH_ENABLED: "true"') == 3

    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "auth_secret_key").write_text("strong-prod-auth-secret-key", encoding="utf-8")
    (secrets_dir / "auth_bootstrap_secret").write_text("strong-prod-bootstrap", encoding="utf-8")

    s = Settings(
        difflore_env="production",
        auth_enabled=True,
        secrets_dir=secrets_dir,
        _env_file=None,
    )
    assert s.auth_enabled is True
