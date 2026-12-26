"""Add repository ingestion and code chunk tables for Milestone 2.

Revision ID: 0002_ingestion_and_chunks
Revises: 0001_initial_schema
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_ingestion_and_chunks"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("indexing_jobs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "progress_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )

    op.create_table(
        "indexed_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.id"],
            name=op.f("fk_indexed_files_branch_id_branches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_indexed_files_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indexed_files")),
        sa.UniqueConstraint(
            "repository_id",
            "branch_id",
            "file_path",
            name=op.f("uq_indexed_files_repository_id"),
        ),
    )
    op.create_index(
        op.f("ix_indexed_files_branch_id"), "indexed_files", ["branch_id"], unique=False
    )
    op.create_index(
        op.f("ix_indexed_files_commit_sha"), "indexed_files", ["commit_sha"], unique=False
    )
    op.create_index(
        op.f("ix_indexed_files_content_sha256"),
        "indexed_files",
        ["content_sha256"],
        unique=False,
    )
    op.create_index(
        op.f("ix_indexed_files_repository_id"), "indexed_files", ["repository_id"], unique=False
    )
    op.create_index(op.f("ix_indexed_files_status"), "indexed_files", ["status"], unique=False)

    op.create_table(
        "code_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("indexed_file_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("symbol_name", sa.String(length=256), nullable=False),
        sa.Column("symbol_type", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=32), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("imports_json", sa.JSON(), nullable=False),
        sa.Column("related_symbols_json", sa.JSON(), nullable=False),
        sa.Column("parent_chunk_id", sa.Uuid(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.id"],
            name=op.f("fk_code_chunks_branch_id_branches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["indexed_file_id"],
            ["indexed_files.id"],
            name=op.f("fk_code_chunks_indexed_file_id_indexed_files"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_chunk_id"],
            ["code_chunks.id"],
            name=op.f("fk_code_chunks_parent_chunk_id_code_chunks"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_code_chunks_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_chunks")),
        sa.UniqueConstraint(
            "repository_id",
            "branch_id",
            "commit_sha",
            "file_path",
            "chunk_index",
            name=op.f("uq_code_chunks_repository_id"),
        ),
    )
    op.create_index(op.f("ix_code_chunks_branch_id"), "code_chunks", ["branch_id"], unique=False)
    op.create_index(op.f("ix_code_chunks_commit_sha"), "code_chunks", ["commit_sha"], unique=False)
    op.create_index(
        op.f("ix_code_chunks_content_sha256"), "code_chunks", ["content_sha256"], unique=False
    )
    op.create_index(op.f("ix_code_chunks_file_path"), "code_chunks", ["file_path"], unique=False)
    op.create_index(
        op.f("ix_code_chunks_indexed_file_id"), "code_chunks", ["indexed_file_id"], unique=False
    )
    op.create_index(op.f("ix_code_chunks_language"), "code_chunks", ["language"], unique=False)
    op.create_index(
        op.f("ix_code_chunks_repository_id"), "code_chunks", ["repository_id"], unique=False
    )
    op.create_index(
        op.f("ix_code_chunks_symbol_type"), "code_chunks", ["symbol_type"], unique=False
    )

    op.create_table(
        "indexing_progress_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("processed_files", sa.Integer(), nullable=False),
        sa.Column("total_files", sa.Integer(), nullable=False),
        sa.Column("chunks_created", sa.Integer(), nullable=False),
        sa.Column("failed_files", sa.Integer(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["indexing_jobs.id"],
            name=op.f("fk_indexing_progress_events_job_id_indexing_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indexing_progress_events")),
    )
    op.create_index(
        op.f("ix_indexing_progress_events_job_id"),
        "indexing_progress_events",
        ["job_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_indexing_progress_events_job_id"), table_name="indexing_progress_events")
    op.drop_table("indexing_progress_events")

    op.drop_index(op.f("ix_code_chunks_symbol_type"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_repository_id"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_language"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_indexed_file_id"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_file_path"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_content_sha256"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_commit_sha"), table_name="code_chunks")
    op.drop_index(op.f("ix_code_chunks_branch_id"), table_name="code_chunks")
    op.drop_table("code_chunks")

    op.drop_index(op.f("ix_indexed_files_status"), table_name="indexed_files")
    op.drop_index(op.f("ix_indexed_files_repository_id"), table_name="indexed_files")
    op.drop_index(op.f("ix_indexed_files_content_sha256"), table_name="indexed_files")
    op.drop_index(op.f("ix_indexed_files_commit_sha"), table_name="indexed_files")
    op.drop_index(op.f("ix_indexed_files_branch_id"), table_name="indexed_files")
    op.drop_table("indexed_files")

    with op.batch_alter_table("indexing_jobs") as batch_op:
        batch_op.drop_column("progress_json")
