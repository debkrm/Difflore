"""Add action_approvals table for Milestone 6 approval-gated changes.

Revision ID: 0003_action_approvals
Revises: 0002_ingestion_and_chunks
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_action_approvals"
down_revision: str | Sequence[str] | None = "0002_ingestion_and_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "action_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("branch_name", sa.String(length=256), nullable=False),
        sa.Column("working_branch", sa.String(length=256), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=True),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("task_description", sa.Text(), nullable=False),
        sa.Column("proposed_diff", sa.Text(), nullable=False),
        sa.Column("touched_files_json", sa.JSON(), nullable=False),
        sa.Column("action_bundle_json", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.id"],
            name=op.f("fk_action_approvals_approved_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_action_approvals_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_action_approvals_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            name=op.f("fk_action_approvals_requested_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_action_approvals_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_action_approvals")),
    )
    op.create_index(
        op.f("ix_action_approvals_repository_id"),
        "action_approvals",
        ["repository_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_action_approvals_request_id"),
        "action_approvals",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_action_approvals_status"),
        "action_approvals",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_action_approvals_workspace_id"),
        "action_approvals",
        ["workspace_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_action_approvals_workspace_id"), table_name="action_approvals")
    op.drop_index(op.f("ix_action_approvals_status"), table_name="action_approvals")
    op.drop_index(op.f("ix_action_approvals_request_id"), table_name="action_approvals")
    op.drop_index(op.f("ix_action_approvals_repository_id"), table_name="action_approvals")
    op.drop_table("action_approvals")
