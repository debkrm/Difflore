"""Integration tests for Alembic migrations and PostgreSQL/SQLAlchemy models."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from difflore.db.models import (
    ActionClass,
    AuditEvent,
    Branch,
    Conversation,
    IndexingJob,
    JobStatus,
    Message,
    Repository,
    ToolExecution,
    User,
    Workspace,
    WorkspaceMembership,
)
from difflore.db.session import create_db_engine, get_session_factory

pytestmark = pytest.mark.integration


def _make_alembic_config(db_url: str) -> Config:
    root_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(root_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(root_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_downgrade_and_core_models_crud(tmp_path: Path) -> None:
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        f"sqlite+pysqlite:///{(tmp_path / 'migrations_test.db').as_posix()}",
    )
    cfg = _make_alembic_config(db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    try:
        table_names = set(inspect(engine).get_table_names())
        expected_tables = {
            "users",
            "workspaces",
            "workspace_memberships",
            "repositories",
            "branches",
            "conversations",
            "messages",
            "indexing_jobs",
            "tool_executions",
            "audit_events",
            "alembic_version",
        }
        assert expected_tables.issubset(table_names)

        SessionFactory = get_session_factory(engine)
        with SessionFactory() as session:
            user = User(external_id="discord-1001", username="alice", display_name="Alice")
            session.add(user)
            session.flush()

            ws = Workspace(name="Core", slug="core", owner_user_id=user.id)
            session.add(ws)
            session.flush()

            membership = WorkspaceMembership(workspace_id=ws.id, user_id=user.id, role="owner")
            repo = Repository(
                workspace_id=ws.id,
                provider="github",
                owner="debkrm",
                name="Difflore",
                full_name="debkrm/Difflore",
                default_branch="main",
            )
            session.add_all([membership, repo])
            session.flush()

            branch = Branch(repository_id=repo.id, name="main", head_commit_sha="1e73896")
            convo = Conversation(
                workspace_id=ws.id,
                repository_id=repo.id,
                user_id=user.id,
                channel_id="chan-1",
                title="Architecture Q&A",
            )
            session.add_all([branch, convo])
            session.flush()

            msg = Message(
                conversation_id=convo.id,
                role="user",
                content="Explain MILESTONES.md",
                metadata_json={"command": "/ask"},
            )
            job = IndexingJob(
                workspace_id=ws.id,
                repository_id=repo.id,
                branch_id=branch.id,
                job_type="sample",
                status=JobStatus.QUEUED.value,
                payload_json={"commit_sha": "1e73896"},
            )
            tool_exec = ToolExecution(
                request_id="req-int-1",
                workspace_id=ws.id,
                user_id=user.id,
                repository_id=repo.id,
                conversation_id=convo.id,
                tool_name="read_file",
                action_class=ActionClass.READ_ONLY.value,
                status="succeeded",
                duration_ms=12,
                params_summary={"path": "MILESTONES.md"},
            )
            audit = AuditEvent(
                request_id="req-int-1",
                workspace_id=ws.id,
                user_id=user.id,
                repository_id=repo.id,
                branch="main",
                commit_sha="1e73896",
                conversation_id=convo.id,
                tool_name="read_file",
                action_class=ActionClass.READ_ONLY.value,
                target_summary="MILESTONES.md",
                outcome="succeeded",
                artifact_refs=[],
                duration_ms=12,
            )
            session.add_all([msg, job, tool_exec, audit])
            session.commit()

            assert session.get(IndexingJob, job.id) is not None
            assert session.get(AuditEvent, audit.id) is not None

        command.downgrade(cfg, "base")
        remaining = set(inspect(engine).get_table_names())
        assert "users" not in remaining
        assert "indexing_jobs" not in remaining

        command.upgrade(cfg, "head")
        restored = set(inspect(engine).get_table_names())
        assert "users" in restored
        assert "indexing_jobs" in restored
    finally:
        engine.dispose()
