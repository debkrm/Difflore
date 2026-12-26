"""Repository ingestion and incremental chunking orchestrator."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from difflore.core.config import Settings, get_settings
from difflore.core.errors import NotFoundError
from difflore.core.logging import redact_secrets
from difflore.db.base import utc_now
from difflore.db.models import (
    Branch,
    CodeChunk,
    IndexedFile,
    IndexingJob,
    IndexingProgressEvent,
    Repository,
)
from difflore.rag.chunker import ChunkCandidate, chunk_file
from difflore.rag.filters import compute_sha256, detect_language, should_ignore_path
from difflore.rag.git_workspace import IsolatedGitWorkspace
from difflore.storage.base import ArtifactStorage

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IndexingSummary:
    """Structured outcome of a repository indexing run."""

    repository_id: str
    branch: str
    commit_sha: str
    mode: str
    total_files: int
    indexed_files: int
    skipped_files: int
    ignored_files: int
    deleted_files: int
    failed_files: int
    chunks_created: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "repository_id": self.repository_id,
            "branch": self.branch,
            "commit_sha": self.commit_sha,
            "mode": self.mode,
            "total_files": self.total_files,
            "indexed_files": self.indexed_files,
            "skipped_files": self.skipped_files,
            "ignored_files": self.ignored_files,
            "deleted_files": self.deleted_files,
            "failed_files": self.failed_files,
            "chunks_created": self.chunks_created,
        }


class RepositoryIndexer:
    """Indexes a Git repository into IndexedFile and CodeChunk rows."""

    def __init__(
        self,
        session: Session,
        storage: ArtifactStorage,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.storage = storage
        self.settings = settings or get_settings()

    def _emit_progress(
        self,
        job: IndexingJob | None,
        *,
        stage: str,
        message: str,
        processed_files: int = 0,
        total_files: int = 0,
        chunks_created: int = 0,
        failed_files: int = 0,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if job is None:
            return
        event = IndexingProgressEvent(
            job_id=job.id,
            stage=stage,
            message=message,
            processed_files=processed_files,
            total_files=total_files,
            chunks_created=chunks_created,
            failed_files=failed_files,
            metadata_json=metadata or {},
        )
        self.session.add(event)
        job.progress_json = {
            "stage": stage,
            "message": message,
            "processed_files": processed_files,
            "total_files": total_files,
            "chunks_created": chunks_created,
            "failed_files": failed_files,
        }
        self.session.commit()

    def index_repository(
        self,
        *,
        repository_id: uuid.UUID,
        clone_url: str,
        branch_name: str | None = None,
        commit_sha: str | None = None,
        mode: str = "incremental",
        job: IndexingJob | None = None,
        allow_local: bool | None = None,
    ) -> tuple[dict[str, Any], str | None]:
        """Clone, filter, chunk, and persist repository files and chunks."""
        repo = self.session.get(Repository, repository_id)
        if repo is None:
            raise NotFoundError(
                "Repository not found", details={"repository_id": str(repository_id)}
            )

        target_branch_name = branch_name or repo.default_branch
        branch = self.session.scalar(
            select(Branch).where(
                Branch.repository_id == repo.id,
                Branch.name == target_branch_name,
            )
        )
        if branch is None:
            branch = Branch(repository_id=repo.id, name=target_branch_name)
            self.session.add(branch)
            self.session.commit()
            self.session.refresh(branch)

        previous_commit = branch.head_commit_sha
        self._emit_progress(
            job,
            stage="cloning",
            message=f"Cloning {repo.full_name} ({commit_sha or target_branch_name})",
        )

        resolve_local = (
            self.settings.ingestion_allow_local_clone if allow_local is None else allow_local
        )
        with IsolatedGitWorkspace(
            clone_url,
            branch=target_branch_name,
            commit_sha=commit_sha,
            timeout_seconds=self.settings.ingestion_clone_timeout_seconds,
            allow_local=resolve_local,
        ) as ws:
            assert ws.repo_dir is not None and ws.resolved_commit_sha is not None
            repo_root = ws.repo_dir.resolve(strict=True)
            resolved_commit = ws.resolved_commit_sha
            tracked_paths = ws.list_tracked_files()

            self._emit_progress(
                job,
                stage="scanning",
                message=f"Scanning {len(tracked_paths)} tracked files at {resolved_commit[:12]}",
                total_files=len(tracked_paths),
                metadata={"commit_sha": resolved_commit, "mode": mode},
            )

            existing_by_path: dict[str, IndexedFile] = {
                row.file_path: row
                for row in self.session.scalars(
                    select(IndexedFile).where(
                        IndexedFile.repository_id == repo.id,
                        IndexedFile.branch_id == branch.id,
                    )
                ).all()
            }

            deleted_count = 0
            tracked_set = {p.as_posix() for p in tracked_paths}
            for old_path, old_row in list(existing_by_path.items()):
                if old_path not in tracked_set:
                    self.session.delete(old_row)
                    existing_by_path.pop(old_path, None)
                    deleted_count += 1

            changed_paths: set[str] | None = None
            if mode == "incremental" and previous_commit and previous_commit != resolved_commit:
                try:
                    deltas = ws.changed_files_between(previous_commit, resolved_commit)
                    changed_paths = {d.path for d in deltas if d.status != "D"}
                except Exception:
                    changed_paths = None

            indexed_count = 0
            skipped_count = 0
            ignored_count = 0
            failed_count = 0
            chunks_created = 0

            for idx, rel_path in enumerate(tracked_paths, start=1):
                rel_posix = rel_path.as_posix()
                abs_path = ws.repo_dir / rel_path

                ignored, _reason = should_ignore_path(
                    rel_path,
                    max_size_bytes=self.settings.ingestion_max_file_size_bytes,
                )
                if ignored:
                    ignored_count += 1
                    continue

                try:
                    if abs_path.is_symlink():
                        ignored_count += 1
                        continue
                    resolved_abs = abs_path.resolve(strict=True)
                    if not resolved_abs.is_relative_to(repo_root):
                        ignored_count += 1
                        continue
                    if not resolved_abs.is_file():
                        ignored_count += 1
                        continue
                    file_size = resolved_abs.stat().st_size
                    ignored_size, _ = should_ignore_path(
                        rel_path,
                        max_size_bytes=self.settings.ingestion_max_file_size_bytes,
                        file_size=file_size,
                    )
                    if ignored_size:
                        ignored_count += 1
                        continue

                    raw_bytes = resolved_abs.read_bytes()
                    ignored_bin, _ = should_ignore_path(
                        rel_path,
                        max_size_bytes=self.settings.ingestion_max_file_size_bytes,
                        file_size=file_size,
                        sample_bytes=raw_bytes[:4096],
                    )
                    if ignored_bin:
                        ignored_count += 1
                        continue

                    content_hash = compute_sha256(raw_bytes)
                    existing = existing_by_path.get(rel_posix)

                    if (
                        mode == "incremental"
                        and existing is not None
                        and existing.status == "indexed"
                        and existing.content_sha256 == content_hash
                        and (changed_paths is None or rel_posix not in changed_paths)
                    ):
                        # Ensure exact file snapshot exists for /docs even for pre-M7 repos.
                        snap_key = f"repos/{repo.id}/{branch.id}/files/{rel_posix}"
                        if not self.storage.exists(snap_key):
                            self.storage.write_bytes(snap_key, raw_bytes)
                        # Same content already indexed on this branch; keep commit_sha current.
                        if existing.commit_sha == resolved_commit:
                            skipped_count += 1
                            continue
                        existing.commit_sha = resolved_commit
                        existing.branch_id = branch.id
                        for chunk in existing.chunks:
                            chunk.commit_sha = resolved_commit
                            chunk.branch_id = branch.id
                        skipped_count += 1
                        continue

                    candidates = chunk_file(
                        rel_path,
                        raw_bytes,
                        fallback_max_lines=self.settings.ingestion_fallback_chunk_lines,
                        fallback_overlap_lines=self.settings.ingestion_fallback_overlap_lines,
                    )
                    line_count = max(
                        1, len(raw_bytes.decode("utf-8", errors="replace").splitlines())
                    )
                    language = detect_language(rel_path)

                    with self.session.begin_nested():
                        if (
                            mode == "full"
                            and existing is not None
                            and existing.commit_sha == resolved_commit
                        ):
                            self.session.execute(
                                delete(CodeChunk).where(CodeChunk.indexed_file_id == existing.id)
                            )
                            self.session.flush()

                        file_row = self._upsert_indexed_file(
                            existing=existing,
                            repository_id=repo.id,
                            branch_id=branch.id,
                            commit_sha=resolved_commit,
                            file_path=rel_posix,
                            content_sha256=content_hash,
                            language=language,
                            size_bytes=file_size,
                            line_count=line_count,
                            status="indexed",
                            error_message=None,
                            chunk_count=len(candidates),
                        )
                        self._replace_file_chunks(
                            file_row=file_row,
                            repository_id=repo.id,
                            branch_id=branch.id,
                            commit_sha=resolved_commit,
                            file_path=rel_posix,
                            candidates=candidates,
                        )
                        self.storage.write_bytes(
                            f"repos/{repo.id}/{branch.id}/files/{rel_posix}",
                            raw_bytes,
                        )
                    existing_by_path[rel_posix] = file_row
                    indexed_count += 1
                    chunks_created += len(candidates)
                except Exception as exc:
                    failed_count += 1
                    safe_err = redact_secrets(str(exc))
                    logger.warning(
                        "Failed to index file; continuing repository job",
                        extra={"file_path": rel_posix, "error": safe_err},
                    )
                    existing = existing_by_path.get(rel_posix)
                    with self.session.begin_nested():
                        file_row = self._upsert_indexed_file(
                            existing=existing,
                            repository_id=repo.id,
                            branch_id=branch.id,
                            commit_sha=resolved_commit,
                            file_path=rel_posix,
                            content_sha256="",
                            language=detect_language(rel_path),
                            size_bytes=0,
                            line_count=0,
                            status="failed",
                            error_message=safe_err,
                            chunk_count=0,
                        )
                    existing_by_path[rel_posix] = file_row

                if idx % 25 == 0 or idx == len(tracked_paths):
                    self._emit_progress(
                        job,
                        stage="chunking",
                        message=f"Processed {idx}/{len(tracked_paths)} files",
                        processed_files=idx,
                        total_files=len(tracked_paths),
                        chunks_created=chunks_created,
                        failed_files=failed_count,
                    )

            branch.head_commit_sha = resolved_commit
            branch.last_indexed_at = utc_now()
            self.session.commit()

            summary = IndexingSummary(
                repository_id=str(repo.id),
                branch=branch.name,
                commit_sha=resolved_commit,
                mode=mode,
                total_files=len(tracked_paths),
                indexed_files=indexed_count,
                skipped_files=skipped_count,
                ignored_files=ignored_count,
                deleted_files=deleted_count,
                failed_files=failed_count,
                chunks_created=chunks_created,
            ).to_dict()

            self._emit_progress(
                job,
                stage="completed",
                message=f"Indexing completed at {resolved_commit[:12]}",
                processed_files=len(tracked_paths),
                total_files=len(tracked_paths),
                chunks_created=chunks_created,
                failed_files=failed_count,
                metadata=summary,
            )

            artifact_ref: str | None = None
            if job is not None:
                artifact_path = f"jobs/{job.id}/index_report.json"
                artifact_ref = self.storage.write_bytes(
                    artifact_path,
                    json.dumps(summary, indent=2).encode("utf-8"),
                )
            return summary, artifact_ref

    def _upsert_indexed_file(
        self,
        *,
        existing: IndexedFile | None,
        repository_id: uuid.UUID,
        branch_id: uuid.UUID | None,
        commit_sha: str,
        file_path: str,
        content_sha256: str,
        language: str,
        size_bytes: int,
        line_count: int,
        status: str,
        error_message: str | None,
        chunk_count: int,
    ) -> IndexedFile:
        if existing is None:
            row = IndexedFile(
                repository_id=repository_id,
                branch_id=branch_id,
                commit_sha=commit_sha,
                file_path=file_path,
                content_sha256=content_sha256,
                language=language,
                size_bytes=size_bytes,
                line_count=line_count,
                status=status,
                error_message=error_message,
                chunk_count=chunk_count,
            )
            self.session.add(row)
            self.session.flush()
            return row

        existing.branch_id = branch_id
        existing.commit_sha = commit_sha
        existing.content_sha256 = content_sha256
        existing.language = language
        existing.size_bytes = size_bytes
        existing.line_count = line_count
        existing.status = status
        existing.error_message = error_message
        existing.chunk_count = chunk_count
        self.session.execute(delete(CodeChunk).where(CodeChunk.indexed_file_id == existing.id))
        self.session.flush()
        return existing

    def _replace_file_chunks(
        self,
        *,
        file_row: IndexedFile,
        repository_id: uuid.UUID,
        branch_id: uuid.UUID | None,
        commit_sha: str,
        file_path: str,
        candidates: list[ChunkCandidate],
    ) -> None:
        # Remove any stale chunks for the same (repo, branch, commit, path) before inserting.
        self.session.execute(
            delete(CodeChunk).where(
                CodeChunk.repository_id == repository_id,
                CodeChunk.branch_id == branch_id,
                CodeChunk.commit_sha == commit_sha,
                CodeChunk.file_path == file_path,
            )
        )
        self.session.flush()

        persisted: list[CodeChunk] = []
        for idx, cand in enumerate(candidates):
            parent_id = (
                persisted[cand.parent_index].id
                if cand.parent_index is not None and 0 <= cand.parent_index < len(persisted)
                else None
            )
            chunk = CodeChunk(
                indexed_file_id=file_row.id,
                repository_id=repository_id,
                branch_id=branch_id,
                commit_sha=commit_sha,
                file_path=file_path,
                chunk_index=idx,
                symbol_name=cand.symbol_name,
                symbol_type=cand.symbol_type,
                language=cand.language,
                start_line=cand.start_line,
                end_line=cand.end_line,
                content=cand.content,
                content_sha256=compute_sha256(cand.content.encode("utf-8")),
                imports_json=cand.imports,
                related_symbols_json=cand.related_symbols,
                parent_chunk_id=parent_id,
                metadata_json=cand.metadata,
            )
            self.session.add(chunk)
            self.session.flush()
            persisted.append(chunk)


def get_repository_indexing_counts(session: Session, repository_id: uuid.UUID) -> dict[str, int]:
    """Return aggregate indexed/failed file and chunk counts for a repository."""
    indexed_files = (
        session.scalar(
            select(func.count(IndexedFile.id)).where(
                IndexedFile.repository_id == repository_id,
                IndexedFile.status == "indexed",
            )
        )
        or 0
    )
    failed_files = (
        session.scalar(
            select(func.count(IndexedFile.id)).where(
                IndexedFile.repository_id == repository_id,
                IndexedFile.status == "failed",
            )
        )
        or 0
    )
    total_chunks = (
        session.scalar(
            select(func.count(CodeChunk.id)).where(CodeChunk.repository_id == repository_id)
        )
        or 0
    )
    return {
        "indexed_files": int(indexed_files),
        "failed_files": int(failed_files),
        "total_chunks": int(total_chunks),
    }
